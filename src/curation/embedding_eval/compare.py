"""The A4 comparison: per-model intervals, arm choice on `dev`, a paired bootstrap of the difference of the two models,
the replication check on `test`, and the verdict (a winner, or that the gold set cannot separate them).

Protocol (decided by the PM, T-020a): same images, same thumbnails, same concept texts, same splits for both models.
An arm is one (model, query text form) run. For each model the arm with the highest primary metric on `dev` is chosen,
then frozen; the two chosen arms are compared on `dev` (the interval of the difference must exclude 0) and the sign must
replicate on `test`. The unit of the bootstrap is the answer key's `split_group`. The answer key has no language column,
so no per-language number exists (no language rule is applied).

T-020b options (profile values, decided before a run): `embedding.bakeoff.primary.siblings` chooses whether an image's
other gold keywords compete in the keyword metric (`keyword@k`, the pre-registered form) or not (`keyword-nosib@k`);
both forms are always reported. `embedding.bakeoff.verdict_on` chooses whether every scored unit decides (`pooled`) or
only the units of folders absent from the pin file (`unpinned`); with a pin file the other scope is reported as a
reading. Per-arm rates carry a group-bootstrap interval beside the binomial one (the binomial interval ignores that the
units of one `split_group` are not independent, review F7 of T-020a)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Set
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .retrieval import concept_scores, hits, keyword_ranks, ranks_of
from .settings import BakeoffSettings, QueryForm
from .snapshot import Arm
from .stats import group_interval, interval, paired_group_bootstrap

SPLITS = ("dev", "test")  # protocol-bound: the values of `labels_gt.split` (contracts/README.md)
EXACT = (
    "gold_exact"  # protocol-bound: the `label_certainty` of a row whose tags the user's folder states exactly
)
KEYWORD, KEYWORD_NOSIB = "keyword", "keyword-nosib"  # protocol-bound: metric names of the keyword level


class CompareError(ValueError):
    """The arms or the answer key cannot be compared."""


@dataclass(frozen=True, slots=True)
class KeyRow:
    split: str
    group: str
    folder: str  # the gold folder of the row (first segment of `source_occurrence_id.relative_path`)


def load_key(key_dir: Path, scenario_kind: str) -> dict[str, KeyRow]:
    """Eligible rows of the scenario's answer key by `relative_path`: gold-exact concept rows that carry tags."""
    import pyarrow.parquet as pq

    scen = pq.read_table(key_dir / "ground_truth_scenarios.parquet").to_pylist()
    ids = {r["scenario_id"] for r in scen if r["kind"] == scenario_kind and r["skipped_reason"] is None}
    if len(ids) != 1:
        raise CompareError(
            f"{key_dir}: expected exactly one built scenario of kind {scenario_kind!r}, found {len(ids)}"
        )
    sid = next(iter(ids))
    out: dict[str, KeyRow] = {}
    for r in pq.read_table(key_dir / "labels_gt.parquet").to_pylist():
        if r["scenario_id"] != sid or r["label_certainty"] != EXACT or not r["expected_tags"]:
            continue
        if r["split"] not in SPLITS:
            raise CompareError(f"labels_gt split {r['split']!r} is not one of {list(SPLITS)}")
        source = (r.get("source_occurrence_id") or {}).get("relative_path")
        if not isinstance(source, str) or "/" not in source:
            raise CompareError(
                f"labels_gt row {r['occurrence_id']} names no gold folder in its source occurrence"
            )
        out[r["occurrence_id"]["relative_path"]] = KeyRow(
            r["split"], r["split_group"], source.split("/", 1)[0]
        )
    if not out:
        raise CompareError(f"scenario {sid!r} has no eligible row")
    return out


@dataclass(frozen=True, slots=True)
class UnitSet:
    """The scored units, identical for every arm: (image, keyword) pairs and images, with split, group and folder."""

    image_paths: tuple[str, ...]
    image_split: tuple[str, ...]
    image_group: tuple[str, ...]
    image_folder: tuple[str, ...]
    kw_image: tuple[int, ...]  # index into image_paths
    kw_slot: tuple[int, ...]  # position of the keyword inside its concept

    def split_of(self, metric: str) -> tuple[str, ...]:
        return self._per_unit(metric, self.image_split)

    def group_of(self, metric: str) -> tuple[str, ...]:
        return self._per_unit(metric, self.image_group)

    def folder_of(self, metric: str) -> tuple[str, ...]:
        return self._per_unit(metric, self.image_folder)

    def _per_unit(self, metric: str, per_image: tuple[str, ...]) -> tuple[str, ...]:
        if metric.startswith(KEYWORD):  # both keyword forms are scored over (image, keyword) units
            return tuple(per_image[i] for i in self.kw_image)
        return per_image


def common_units(arms: list[Arm], key: dict[str, KeyRow]) -> UnitSet:
    first = arms[0]
    shared = set(key)
    for a in arms:
        shared &= set(a.paths)
        if a.folder_order != first.folder_order or [len(k) for k in a.concept_keywords] != [
            len(k) for k in first.concept_keywords
        ]:
            raise CompareError(f"arm {a.name!r} has other concepts or keywords than arm {first.name!r}")
        # Same keywords up to letter case: the `lowercase` query form (concepts.text) changes the case of the encoded
        # text by design, so an arm that keeps the case still scores the same keywords.
        if [a.keyword_texts[i].casefold() for ks in a.concept_keywords for i in ks] != [
            first.keyword_texts[i].casefold() for ks in first.concept_keywords for i in ks
        ]:
            raise CompareError(f"arm {a.name!r} encoded other keyword texts than arm {first.name!r}")
    paths = sorted(shared)
    if not paths:
        raise CompareError("the arms share no image of the answer key")
    folder_of = {p: f for p, f in zip(first.paths, first.folders, strict=True)}
    concept_of = {f: i for i, f in enumerate(first.folder_order)}
    kw_image: list[int] = []
    kw_slot: list[int] = []
    for n, p in enumerate(paths):
        for slot in range(len(first.concept_keywords[concept_of[folder_of[p]]])):
            kw_image.append(n)
            kw_slot.append(slot)
    return UnitSet(
        image_paths=tuple(paths),
        image_split=tuple(key[p].split for p in paths),
        image_group=tuple(key[p].group for p in paths),
        image_folder=tuple(key[p].folder for p in paths),
        kw_image=tuple(kw_image),
        kw_slot=tuple(kw_slot),
    )


def outcomes(arm: Arm, units: UnitSet, settings: BakeoffSettings) -> dict[str, np.ndarray]:
    """Per-unit hit arrays of one arm: `keyword@k` and `keyword-nosib@k` over keyword units, `concept[<form>]@k` over
    images."""
    index = {p: i for i, p in enumerate(arm.paths)}
    rows = np.asarray([index[p] for p in units.image_paths])
    concept_of = {f: i for i, f in enumerate(arm.folder_order)}
    own_concept = np.asarray([concept_of[arm.folders[r]] for r in rows])
    kw_images = arm.images[rows[np.asarray(units.kw_image)]]
    own_kw = np.asarray(
        [arm.concept_keywords[own_concept[i]][s] for i, s in zip(units.kw_image, units.kw_slot, strict=True)]
    )
    # the image's other gold keywords: every keyword of its folder (decision 81: each is a correct label of the image)
    siblings = [list(arm.concept_keywords[own_concept[i]]) for i in units.kw_image]
    out: dict[str, np.ndarray] = {}
    kranks = keyword_ranks(kw_images, arm.keyword_vectors, own_kw)
    free = keyword_ranks(kw_images, arm.keyword_vectors, own_kw, excluded=siblings)
    for k in settings.top_ks:
        out[f"{KEYWORD}@{k}"] = hits(kranks, k)
        out[f"{KEYWORD_NOSIB}@{k}"] = hits(free, k)
    for form in settings.forms:
        if any(kind not in arm.concept_vectors for kind in form.kinds):
            continue  # the arm was not run with that query kind; the report lists what was missing
        scores = concept_scores(arm.images[rows], arm.concept_vectors, form.kinds, form.pooling)
        cranks = ranks_of(scores, own_concept)
        for k in settings.top_ks:
            out[f"concept[{form.label()}]@{k}"] = hits(cranks, k)
    return out


def selection(metric: str, units: UnitSet, split: str, scope: str, pinned: Set[str] | None) -> np.ndarray:
    """Units of `metric` on `split` inside the scope: `pooled` = all of them, `unpinned` = those whose gold folder is
    not in the pin file."""
    sel = np.asarray([s == split for s in units.split_of(metric)])
    if scope == "unpinned":
        if pinned is None:
            raise CompareError("the unpinned scope needs the pinned folders (ground_truth.split.pinned)")
        sel &= np.asarray([f not in pinned for f in units.folder_of(metric)])
    return sel


def summarise(
    result: dict[str, np.ndarray],
    units: UnitSet,
    settings: BakeoffSettings,
    scope: str = "pooled",
    pinned: Set[str] | None = None,
) -> dict[str, dict[str, dict[str, Any]]]:
    """metric -> split -> {n, hits, rate, low, high, group_low, group_high, groups}: the binomial interval of the
    profile's method and confidence (units taken as independent) and the percentile interval of a bootstrap over whole
    `split_group`s (the profile's resamples and seed)."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for metric, arr in result.items():
        out[metric] = {}
        groups_all = units.group_of(metric)
        for split in SPLITS:
            sel = selection(metric, units, split, scope, pinned)
            picked = arr[sel]
            k, n = int(picked.sum()), int(picked.size)
            lo, hi = interval(k, n, settings.interval_method, settings.confidence)
            groups = [g for g, m in zip(groups_all, sel, strict=True) if m]
            glo, ghi = (
                group_interval(
                    picked,
                    groups,
                    resamples=settings.resamples,
                    seed=settings.seed,
                    confidence=settings.confidence,
                )
                if n
                else (None, None)
            )
            out[metric][split] = {
                "n": n,
                "hits": k,
                "rate": k / n if n else None,
                "low": lo,
                "high": hi,
                "group_low": glo,
                "group_high": ghi,
                "groups": len(set(groups)),
            }
    return out


def primary_metric(settings: BakeoffSettings) -> str:
    if settings.primary_level == "keyword":
        name = KEYWORD if settings.siblings == "count" else KEYWORD_NOSIB
        return f"{name}@{settings.primary_k}"
    # the concept level is judged under the first listed query form (profile order is the declared preference)
    return f"concept[{settings.forms[0].label()}]@{settings.primary_k}"


def choose_arms(
    arms: list[Arm], summaries: dict[str, dict[str, dict[str, dict[str, Any]]]], metric: str
) -> dict[str, str]:
    """image model -> name of its best arm on `dev` (highest rate; the first name in sorted order breaks a tie)."""
    by_model: dict[str, list[str]] = defaultdict(list)
    for a in arms:
        by_model[a.image_model].append(a.name)
    chosen: dict[str, str] = {}
    for model, names in by_model.items():
        ranked = sorted(names, key=lambda n: (-(summaries[n][metric]["dev"]["rate"] or 0.0), n))
        chosen[model] = ranked[0]
    return chosen


def verdict(difference: dict[str, dict[str, float]], a_name: str, b_name: str) -> dict[str, Any]:
    """`difference[split]` = {diff, low, high} of (a - b). A winner needs the dev interval to exclude 0 and the same sign
    on test; anything else is "cannot separate" (never a winner the intervals do not support, R-004)."""
    dev, test = difference["dev"], difference["test"]
    dev_separates = dev["low"] > 0 or dev["high"] < 0
    sign = 1 if dev["diff"] > 0 else -1 if dev["diff"] < 0 else 0
    replicates = sign != 0 and (test["diff"] > 0) == (sign > 0) and test["diff"] != 0
    if dev_separates and replicates:
        return {
            "winner": a_name if sign > 0 else b_name,
            "separated": True,
            "dev_separates": True,
            "test_replicates": True,
        }
    return {"winner": None, "separated": False, "dev_separates": dev_separates, "test_replicates": replicates}


def _difference(
    a: np.ndarray,
    b: np.ndarray,
    metric: str,
    units: UnitSet,
    settings: BakeoffSettings,
    scope: str,
    pinned: Set[str] | None,
) -> dict[str, dict[str, float]] | None:
    """The paired group bootstrap of a - b per split inside the scope; None when a split has no unit there."""
    out: dict[str, dict[str, float]] = {}
    for split in SPLITS:
        sel = selection(metric, units, split, scope, pinned)
        if not sel.any():
            return None
        groups = [g for g, m in zip(units.group_of(metric), sel, strict=True) if m]
        d, lo, hi = paired_group_bootstrap(
            a[sel],
            b[sel],
            groups,
            resamples=settings.resamples,
            seed=settings.seed,
            confidence=settings.confidence,
        )
        out[split] = {"diff": d, "low": lo, "high": hi, "groups": len(set(groups))}
    return out


def compare(
    arms: list[Arm], key: dict[str, KeyRow], settings: BakeoffSettings, pinned: Set[str] | None = None
) -> dict[str, Any]:
    """`pinned`: the folders of the pin file (`ground_truth.split.pinned`), or None when the profile names none."""
    if len({a.name for a in arms}) != len(arms):
        raise CompareError("arm names must be distinct")
    if (settings.pinned is None) != (pinned is None):
        raise CompareError("the pinned folders must be given exactly when ground_truth.split.pinned is set")
    scope = settings.verdict_on
    units = common_units(arms, key)
    results = {a.name: outcomes(a, units, settings) for a in arms}
    summaries = {name: summarise(res, units, settings, scope, pinned) for name, res in results.items()}
    metric = primary_metric(settings)
    if any(metric not in res for res in results.values()):
        raise CompareError(f"the primary metric {metric!r} is missing in an arm")
    chosen = choose_arms(arms, summaries, metric)
    if len(chosen) != 2:
        raise CompareError(f"the bake-off compares two models, the arms hold {len(chosen)}")
    (model_a, name_a), (model_b, name_b) = sorted(chosen.items(), key=lambda kv: kv[1])
    a_res, b_res = results[name_a][metric], results[name_b][metric]
    difference = _difference(a_res, b_res, metric, units, settings, scope, pinned)
    if difference is None:
        raise CompareError(f"the {scope} scope holds no {metric} unit on a split; no verdict can be computed")
    decision = verdict(difference, name_a, name_b)
    reading: dict[str, Any] | None = None
    if pinned is not None:  # the other scope, reported beside the verdict, never deciding
        other = "pooled" if scope == "unpinned" else "unpinned"
        other_diff = _difference(a_res, b_res, metric, units, settings, other, pinned)
        reading = {
            "scope": other,
            "difference_a_minus_b": other_diff,
            # the arms stay those chosen on the verdict scope's dev; they are not re-chosen on this scope
            "verdict_with_these_arms": None if other_diff is None else verdict(other_diff, name_a, name_b),
        }
    # the query form of the S3 concept level, per chosen arm: highest primary-k rate on dev (reported, frozen for test)
    forms: dict[str, Any] = {}
    for name in (name_a, name_b):
        candidates = [
            (f, summaries[name].get(f"concept[{f.label()}]@{settings.primary_k}")) for f in settings.forms
        ]
        scored = [(f, s) for f, s in candidates if s is not None]
        if scored:
            best: QueryForm = sorted(scored, key=lambda fs: (-(fs[1]["dev"]["rate"] or 0.0), fs[0].label()))[
                0
            ][0]
            forms[name] = best.label()
    image_metric = f"concept[{settings.forms[0].label()}]@{settings.primary_k}"
    return {
        "metric": metric,
        "siblings": settings.siblings,
        "verdict_on": scope,
        "pinned_folders": None if pinned is None else len(pinned),
        "n_images": len(units.image_paths),
        "n_keyword_units": len(units.kw_image),
        "images_per_split": {s: int(selection(image_metric, units, s, scope, pinned).sum()) for s in SPLITS},
        "groups_per_split": {
            s: len(
                {
                    g
                    for g, m in zip(
                        units.image_group, selection(image_metric, units, s, scope, pinned), strict=True
                    )
                    if m
                }
            )
            for s in SPLITS
        },
        "arms": {
            a.name: {
                "image_model": a.image_model,
                "text_model": a.text_model,
                "profile_sha256": a.profile_sha256,
            }
            for a in arms
        },
        "summaries": summaries,
        "chosen_arms": {"a": name_a, "b": name_b, "models": {name_a: model_a, name_b: model_b}},
        "difference_a_minus_b": difference,
        "verdict": decision,
        "reading": reading,
        "concept_query_form_of_chosen_arms": forms,
        "per_language": "not reported: the answer key has no language column and no per-keyword language; no language rule is applied",
    }
