"""Settings of the per-folder probe (T-032, decision 461): `concepts.probe` (the stage), `router.probe` (use A, S6) and
`decision.probe` (uses B and C, S8). Every value is a validated profile value; a missing key is refused, never
defaulted. A cut that still holds the `fit_from_gt` sentinel reads as None: its use is inert until the probe fit writes
it with an evidence report (R-004)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from curation.profile.enums import GPU_COMPUTE
from curation.profile.sentinels import Sentinel

from .errors import ProbeConfigError

# protocol-bound: the two health classes every per-class cut is given for (S3 `folder_health.healthy`)
HEALTH_CLASSES = ("healthy", "unhealthy")
# protocol-bound: the floating-point widths the solver supports (`concepts.probe.precision`)
PRECISIONS = ("float32", "float64")
# protocol-bound: the sentinel a fitted cut holds until the probe fit writes it
FIT_SENTINEL = "fit_from_gt"
# protocol-bound (T-032X arm c): the two S7 queue orders of `router.probe.priority`
PRIORITY_P_OWN = "p_own"
PRIORITY_PROBE_DOUBT = "probe_doubt"
PRIORITIES = (PRIORITY_P_OWN, PRIORITY_PROBE_DOUBT)
# protocol-bound: the layout of the probe shards; a change re-runs every probe shard
PROBE_LAYOUT = "probe.v1"
# artifact-bound: centroid deduplication counts each distinct content once in S2 plan order.
HARD_CENTROID_REVISION = 2


@dataclass(frozen=True, slots=True)
class ProbeSettings:
    """`concepts.probe`. `compute` picks the worker kind (gpu: the devices of `runtime.gpus`, one or several; cpu:
    `cpu_processes` worker processes); devices, workers and the block width are not results and stay out of the
    stage hash (`view`)."""

    enabled: bool
    compute: str
    cpu_processes: int
    precision: str
    folds: int
    min_positives: int
    negatives_per_concept: int
    l2: float
    max_iter: int
    tolerance: float
    seed: int
    concept_block: int
    calibrator_artifact: str
    population_cache_max_bytes: int
    # T-032X (decision 473, arm a): `concepts.probe.hard_negatives`. count 0 is off (no extra negative, the stage hash
    # of a profile without hard negatives); the nearest-concept search reuses the `concepts.tree.search` index.
    # The defaults exist only for
    # hand-built test settings: `from_values` requires every key.
    hard_count: int = 0
    hard_neighbors: int = 1
    hard_search: Any = None  # `curation.concepts.tree.settings.SearchSettings` when hard_count > 0, else None

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> ProbeSettings:
        concepts = _block(values, "concepts")
        b = _block(concepts, "concepts.probe", name="probe")
        w = "concepts.probe"
        enabled = _bool(b, w, "enabled")
        compute = _enum(b, w, "compute", GPU_COMPUTE)
        precision = _enum(b, w, "precision", PRECISIONS)
        folds = _int(b, w, "folds", 2)
        min_positives = _int(b, w, "min_positives", 1)
        artifact = _get(b, w, "calibrator_artifact")
        plain = isinstance(artifact, str) and artifact not in ("", ".", "..")
        if not plain or "/" in artifact or "\\" in artifact:
            raise ProbeConfigError(f"{w}.calibrator_artifact must be a plain file name, got {artifact!r}")
        hb = _block(b, f"{w}.hard_negatives", name="hard_negatives")
        hard_count = _int(hb, f"{w}.hard_negatives", "count", 0)
        hard_neighbors = _int(hb, f"{w}.hard_negatives", "neighbors", 1)
        return cls(
            enabled=enabled,
            compute=compute,
            cpu_processes=_int(b, w, "cpu_processes", 1),
            precision=precision,
            folds=folds,
            min_positives=min_positives,
            negatives_per_concept=_int(b, w, "negatives_per_concept", 1),
            l2=_positive(b, w, "l2"),
            max_iter=_int(b, w, "max_iter", 1),
            tolerance=_positive(b, w, "tolerance"),
            seed=_int(b, w, "seed", 0),
            concept_block=_int(b, w, "concept_block", 1),
            calibrator_artifact=artifact,
            population_cache_max_bytes=_int(b, w, "population_cache_max_bytes", 1),
            hard_count=hard_count,
            hard_neighbors=hard_neighbors,
            hard_search=_tree_search(values) if hard_count > 0 else None,
        )

    @classmethod
    def from_config(cls, config: Any) -> ProbeSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))

    def view(self) -> dict[str, Any]:
        """What changes a probe result (hashed): the plan (folds, seed, negatives, minimum positives) and the solver
        (precision, l2, iterations, tolerance). `compute`, `cpu_processes` and `concept_block` are not results: the
        block width cuts the shards and enters each block's input digest instead."""
        return {
            "layout": PROBE_LAYOUT,
            "precision": self.precision,
            "folds": self.folds,
            "min_positives": self.min_positives,
            "negatives_per_concept": self.negatives_per_concept,
            "l2": self.l2,
            "max_iter": self.max_iter,
            "tolerance": self.tolerance,
            "seed": self.seed,
            **self._hard_view(),
        }

    def _hard_view(self) -> dict[str, Any]:
        """Hashed only when on, so a profile without hard negatives keeps its probe stage hash byte for byte. The search
        values that change the neighbours and the indexed route enter."""
        if self.hard_count == 0:
            return {}
        s = self.hard_search
        return {
            "hard_negatives": {
                "centroid_revision": HARD_CENTROID_REVISION,
                "count": self.hard_count,
                "neighbors": self.hard_neighbors,
                "search": {
                    "method": f"{s.method}:probe-index-v1",  # artifact-bound search identity for calibrator freshness
                    "block_rows": s.block_rows,
                    "index_factory": s.index_factory,
                    "nprobe": s.nprobe,
                    "train_rows": s.train_rows,
                },
            }
        }

    def stage_view(self) -> dict[str, Any]:
        """Stage-only search batching identity; calibrator documents retain their existing schema."""
        view = self.view()
        if self.hard_count > 0:
            view["hard_negatives"]["search"]["route"] = "faiss_index_v1"
        return view


@dataclass(frozen=True, slots=True)
class ClassCuts:
    """One cut per health class (None: still `fit_from_gt`, the use is inert for that class)."""

    healthy: float | None
    unhealthy: float | None

    def of(self, healthy: bool) -> float | None:
        return self.healthy if healthy else self.unhealthy

    def view(self) -> dict[str, float | None]:
        return {"healthy": self.healthy, "unhealthy": self.unhealthy}


@dataclass(frozen=True, slots=True)
class AbsentPair:
    """Use A of one health class: `absent` when `p_own <= p_own_max` AND `p_probe <= p_probe_max` (two signals)."""

    p_own_max: float | None
    p_probe_max: float | None

    @property
    def fitted(self) -> bool:
        return self.p_own_max is not None and self.p_probe_max is not None


@dataclass(frozen=True, slots=True)
class RouterProbe:
    """`router.probe` (use A) with the stage settings S6 needs to read and calibrate the probe scores."""

    stage: ProbeSettings
    healthy: AbsentPair
    unhealthy: AbsentPair
    # T-032X (decision 473, arm c): `router.probe.priority`, the S7 queue order. `p_own` is today's order (closeness of
    # the text probability to the middle of the cheap decision); `probe_doubt` puts the highest probe doubt first
    # (priority 1 - p_probe). It orders requests only: no band, cut or outcome reads it.
    priority: str = PRIORITY_P_OWN

    def of(self, healthy: bool) -> AbsentPair:
        return self.healthy if healthy else self.unhealthy

    def view(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "stage": self.stage.view(),
            "artifact": self.stage.calibrator_artifact,
            "absent": {
                c: {"p_own_max": p.p_own_max, "p_probe_max": p.p_probe_max}
                for c, p in (("healthy", self.healthy), ("unhealthy", self.unhealthy))
            },
        }
        if self.priority != PRIORITY_P_OWN:  # today's order hashes as before the key existed
            out["priority"] = self.priority
        return out

    @property
    def any_fitted(self) -> bool:
        return self.healthy.fitted or self.unhealthy.fitted

    @property
    def orders_by_probe(self) -> bool:
        return self.priority == PRIORITY_PROBE_DOUBT

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> RouterProbe | None:
        """None when `concepts.probe.enabled` is false (S6 then hashes and routes exactly as before T-032)."""
        stage = ProbeSettings.from_values(values)
        router = _block(values, "router")
        b = _block(router, "router.probe", name="probe")
        absent = _block(b, "router.probe.absent", name="absent")
        pairs = []
        for c in HEALTH_CLASSES:
            cb = _block(absent, "router.probe.absent", name=c)
            w = f"router.probe.absent.{c}"
            pairs.append(AbsentPair(_cut(cb, w, "p_own_max"), _cut(cb, w, "p_probe_max")))
        order = _enum(b, "router.probe", "priority", PRIORITIES)
        if not stage.enabled:
            return None
        return cls(stage, pairs[0], pairs[1], order)


@dataclass(frozen=True, slots=True)
class DecisionProbe:
    """`decision.probe`: use B (`doubt_p_max`: a kept image at or below it is flagged `PROBE_DOUBT`) and use C
    (`confirm_p_min`: an uncertain image at or above it is kept unflagged, `PROBE_CONFIRMED`)."""

    doubt_p_max: ClassCuts
    confirm_p_min: ClassCuts

    def view(self) -> dict[str, Any]:
        return {"doubt_p_max": self.doubt_p_max.view(), "confirm_p_min": self.confirm_p_min.view()}

    @property
    def any_fitted(self) -> bool:
        """Some use B or C cut holds a value; while none does, no probe rule of S8 can fire."""
        cuts = (self.doubt_p_max, self.confirm_p_min)
        return any(v is not None for c in cuts for v in (c.healthy, c.unhealthy))

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> DecisionProbe | None:
        """None when `concepts.probe.enabled` is false (S8 then decides exactly as before T-032)."""
        stage = ProbeSettings.from_values(values)
        decision = _block(values, "decision")
        b = _block(decision, "decision.probe", name="probe")
        cuts = []
        for name in ("doubt_p_max", "confirm_p_min"):
            cb = _block(b, f"decision.probe.{name}", name=name)
            w = f"decision.probe.{name}"
            cuts.append(ClassCuts(_cut(cb, w, "healthy"), _cut(cb, w, "unhealthy")))
        for c in HEALTH_CLASSES:
            doubt, confirm = cuts[0].of(c == "healthy"), cuts[1].of(c == "healthy")
            if doubt is not None and confirm is not None and not doubt < confirm:
                raise ProbeConfigError(
                    f"decision.probe.doubt_p_max.{c} ({doubt}) must be below decision.probe.confirm_p_min.{c} "
                    f"({confirm}): one probability cannot both flag and confirm an image"
                )
        if not stage.enabled:
            return None
        return cls(cuts[0], cuts[1])


def calibrator_required(router: RouterProbe | None, decision: DecisionProbe | None) -> bool:
    """A probe cut is fitted (use A in S6, B or C in S8), so the probe calibrator file must exist (T-032). The one rule
    S6 (`RouterSettings.probe_calibrator_required`) and every routing reader (`router.run.routing_probe`) apply."""
    return router is not None and (
        router.any_fitted or router.orders_by_probe or (decision is not None and decision.any_fitted)
    )


def _tree_search(values: Mapping[str, Any]) -> Any:
    """`concepts.tree.search` read with the S3 tree's own validation (the hard-negative search reuses its engine and
    its exact cut). Imported here, not at module level: `curation.concepts` imports the probe stage."""
    from curation.concepts.tree.settings import SearchSettings
    from curation.profile.enums import DEDUP_INDEX_METHODS

    tree = _block(_block(values, "concepts"), "concepts.tree", name="tree")
    search = _block(tree, "concepts.tree.search", name="search")
    index = _block(search, "concepts.tree.search.index", name="index")
    w = "concepts.tree.search"
    factory = _get(index, f"{w}.index", "factory")
    if not isinstance(factory, str) or not factory:
        raise ProbeConfigError(f"{w}.index.factory must be a FAISS index_factory string, got {factory!r}")
    return SearchSettings(
        method=_enum(search, w, "method", tuple(DEDUP_INDEX_METHODS)),
        exact_below_concepts=_int(search, w, "exact_below_concepts", 0),
        block_rows=_int(search, w, "block_rows", 1),
        index_factory=factory,
        nprobe=_int(index, f"{w}.index", "nprobe", 1),
        train_rows=_int(index, f"{w}.index", "train_rows", 1),
    )


# ---- validators (dotted keys in every message) -----------------------------------------------------------------------
def _block(values: Mapping[str, Any], where: str, *, name: str | None = None) -> Mapping[str, Any]:
    node = values.get(name if name is not None else where)
    path = where if name is None or where.endswith(name) else f"{where}.{name}"
    if not isinstance(node, Mapping):
        raise ProbeConfigError(f"{path} must be a mapping")
    return node


def _get(block: Mapping[str, Any], where: str, key: str) -> Any:
    if key not in block:
        raise ProbeConfigError(f"{where}.{key} is missing")
    return block[key]


def _bool(block: Mapping[str, Any], where: str, key: str) -> bool:
    v = _get(block, where, key)
    if not isinstance(v, bool):
        raise ProbeConfigError(f"{where}.{key} must be a boolean, got {v!r}")
    return v


def _enum(block: Mapping[str, Any], where: str, key: str, allowed: tuple[str, ...]) -> str:
    v = _get(block, where, key)
    if not isinstance(v, str) or v not in allowed:
        raise ProbeConfigError(f"{where}.{key} must be one of {', '.join(allowed)}, got {v!r}")
    return v


def _int(block: Mapping[str, Any], where: str, key: str, lo: int) -> int:
    v = _get(block, where, key)
    if isinstance(v, bool) or not isinstance(v, int) or v < lo:
        raise ProbeConfigError(f"{where}.{key} must be an integer >= {lo}, got {v!r}")
    return int(v)


def _positive(block: Mapping[str, Any], where: str, key: str) -> float:
    v = _get(block, where, key)
    if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v) or not v > 0:
        raise ProbeConfigError(f"{where}.{key} must be a finite number above 0, got {v!r}")
    return float(v)


def _cut(block: Mapping[str, Any], where: str, key: str) -> float | None:
    """A fitted probability cut in [0, 1], or None while it holds `fit_from_gt`."""
    v = _get(block, where, key)
    if isinstance(v, Sentinel):
        if v.name != FIT_SENTINEL:
            raise ProbeConfigError(f"{where}.{key} may hold only the sentinel {FIT_SENTINEL}, got {v.name}")
        return None
    if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v) or not 0 <= v <= 1:
        raise ProbeConfigError(f"{where}.{key} must be a probability in [0, 1] or {FIT_SENTINEL}, got {v!r}")
    return float(v)
