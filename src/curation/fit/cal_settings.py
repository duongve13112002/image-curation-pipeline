"""Validated settings of the calibration fits (T-022b): S6's calibrator and band limits, S7's calibration, the keyword
verification cut and S8's two VLM limits.

Same contract as `settings.py`: validated from a plain mapping, a missing or sentinel value is refused with its dotted key,
nothing has a default (AGENTS.md section 5). The router targets are read only when the router fit runs and the VLM
precision targets only when the VLM fit runs, so a run that fits one never needs the other's (user-supplied) numbers.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, NamedTuple

from curation.ground_truth.keywords import Compare
from curation.ground_truth.user_verdicts import UserVerdictError, compare_of
from curation.profile.sentinels import Sentinel
from curation.router.calibrator import NULLABLE as NULLABLE  # one list with S6 (router_calibrator.v0)
from curation.router.settings import (
    FEATURES,
    KEYWORD_FEATURES,
    REFERENCE_ANN_NEEDS_BLOCK,
    check_calibrator_features,
    check_reference_head_features,
)
from curation.storage.keys import same_key

from .intervals import METHODS
from .pairs import CROSS_RULES, KIND_CANDIDATE, KIND_KEYWORD, KIND_OWN
from .settings import CONFIRM_RULES, _block, _get, _int, _number, _text_in

# protocol-bound (profile key names; profile rules `vlm_decision_bands`, `vlm_candidate_bands`): request kind ->
# (present key, absent key). The keyword kind has one key and no pair.
VLM_BAND_KEYS: dict[str, tuple[str, str]] = {
    KIND_OWN: ("decision.vlm_present_p_min", "decision.vlm_absent_p_max"),
    KIND_CANDIDATE: ("decision.vlm_candidate_present_p_min", "decision.vlm_candidate_absent_p_max"),
}
VLM_BAND_KEYS_FLAT = tuple(key for pair in VLM_BAND_KEYS.values() for key in pair)


@dataclass(frozen=True)
class CalSettings:
    recall_target: float
    interval_method: str
    confidence: float
    min_items_per_class: int
    confirm: str
    seed: int
    l2: float
    max_iter: int
    tolerance: float
    cv_folds: int
    isotonic_min_per_class: int
    isotonic_min_block_rows: int  # T-KWFIX: no isotonic level rests on fewer rows (a smaller block is pooled)
    reliability_bins: int
    bootstrap_resamples: int
    ece_max: float
    # the four router keys below are read only for the router fit (T-P3BATCH2 item 5): a VLM-only fit holds the empty
    # values, so a router-only change cannot move its stage hash and a profile without them loads there
    features: tuple[str, ...]  # router.calibrator.features
    keyword_features: tuple[str, ...]  # router.calibrator.keyword_features
    top_k: int | None  # concepts.top_k
    reference_ann: bool | None  # router.candidates.reference_ann (T-REFINFO B5); read only for the router fit
    keyword_cross_rows: str | None  # fit.keyword_labels.cross_concept_rows; read only for the router fit
    router_artifact: str  # router.calibrator.artifact; "" when the router is not fitted
    vlm_artifact: str
    precision_target: float | None  # router.precision_target; read only for the router fit
    # router.candidate_recall_target (T-CANDKEYS, decisions 244, 246): the recall `candidate_p_min` is fitted against, so
    # `recall_target` stays the target of every other cut; read only for the router fit
    candidate_recall_target: float | None
    vlm_precision_present: float | None  # fit.vlm_precision_min.present; read only for the VLM fit
    vlm_precision_keyword: float | None
    # T-VLMKINDS (read only for the VLM fit): the candidate kind's precision target, the calibration group of each request
    # kind (`vlm.stage.calibration_kinds`), the collection runs the fit reads (`fit.vlm_runs`: id, data root or None for the
    # profile's own) and the profile's collection artifact name (`vlm.stage.calibration_artifact`, never the fit's output)
    vlm_precision_candidate: float | None
    vlm_kind_groups: Mapping[str, str]
    vlm_runs: tuple[VlmRunEntry, ...]
    vlm_collection_artifact: str  # `vlm.stage.calibration_artifact`: reserved for every fit (F5)
    # T-ABSPOP fix round 1: the band keys the profile already holds (an earlier fit's overlay), read only for the router fit.
    # They are never fitted values of this run: they bound this run's other band cut so the merged profile keeps
    # `router.absent_p_max < router.present_p_min` (profile rule `router_bands`). None: not held (a `fit_from_*` sentinel or no
    # key); a `*_problem` text: the key is held as something that is not a number in (0, 1], so the bound cannot be read.
    held_present_p_min: float | None = None
    held_present_problem: str | None = None
    held_absent_p_max: float | None = None
    held_absent_problem: str | None = None
    # T-VLMHELD: the same for the VLM band pairs (`VLM_BAND_KEYS`, profile rules `vlm_decision_bands` and
    # `vlm_candidate_bands`), read only for the VLM fit. `held_vlm`: (key, value) of each key held as a number in (0, 1];
    # `held_vlm_problems`: (key, reason) of each key held as anything else, or of all four when the overlay does not load.
    # A sentinel or absent key is in neither. Both enter `view()` only when non-empty, so an unheld profile keeps its hashes.
    held_vlm: tuple[tuple[str, float], ...] = ()
    held_vlm_problems: tuple[tuple[str, str], ...] = ()
    # T-LABELFIX: `fit.user_verdicts.file` (null or absent = no user verdicts) and the keyword comparison the verdicts are
    # joined through (`input.folder_mode.keyword_compare`, read only when a file is named)
    user_verdicts_file: str | None = None
    keyword_compare: Compare | None = None
    # T-KWREFIT (decisions 552, 561): `fit.vlm_label_exclusions.file`, read for the VLM fit (block required, null = none).
    # In `view()` only when named (with the comparison); the table's report (name, digest, use) also enters the VLM job digest
    vlm_label_exclusions_file: str | None = None
    # T-REFFALLBACK (decision 292): `router.reference.features` and `.artifact`, read only for the router fit; None: the
    # block is absent (references off), and the view keeps the stage hashes of a profile without it
    reference_features: tuple[str, ...] | None = None
    reference_artifact: str | None = None

    @classmethod
    def from_values(
        cls,
        values: Mapping[str, Any],
        *,
        router: bool,
        vlm: bool,
        held: Mapping[str, Any] | str | None = None,
    ) -> CalSettings:
        """`held` is what the overlay reload checks (`overlay_view`): its values, or the reason they cannot be read. Without
        it the held cuts come from `values` itself (a caller whose profile is the file the merge keeps)."""
        decision = _block(values, "", "decision")
        truth = _block(values, "", "ground_truth")
        intervals = _block(truth, "ground_truth", "intervals")
        fit = _block(values, "", "fit")
        cal = _block(fit, "fit", "calibration")
        rtr = _block(values, "", "router") if router else {}
        calibrator = _block(rtr, "router", "calibrator") if router else {}
        stage = _block(_block(values, "", "vlm"), "vlm", "stage")
        concepts = _block(values, "", "concepts") if router else {}
        where = "fit.calibration"

        def names(key: str, allowed: tuple[str, ...]) -> tuple[str, ...]:
            raw = _get(calibrator, "router.calibrator", key)
            if (
                not isinstance(raw, list | tuple)
                or not raw
                or len(set(raw)) != len(raw)
                or any(n not in allowed for n in raw)
            ):
                from .settings import _bad

                raise _bad(
                    f"router.calibrator.{key}", f"must be distinct names of {list(allowed)}, got {raw!r}"
                )
            return tuple(raw)

        def fraction(block: Mapping[str, Any], path: str, key: str) -> float:
            return _number(block, path, key, lambda v: 0 < v <= 1, "a number in (0, 1]")

        vp = _block(fit, "fit", "vlm_precision_min") if vlm else {}
        vlm_artifact = _plain_name(fit, "fit", "vlm_artifact") if vlm else ""
        # fix round 1 (F5): read for every fit, so no artifact of any fit (a router-only one too) is written over the file
        # S7 reads; names compare up to case (`same_key`)
        collection_artifact = _plain_name(stage, "vlm.stage", "calibration_artifact")
        if vlm and same_key(vlm_artifact, collection_artifact):
            from .settings import _bad

            raise _bad(
                "fit.vlm_artifact",
                f"{vlm_artifact!r} is the profile's vlm.stage.calibration_artifact: the fit would overwrite the collection "
                "file S7 reads (the identity map of the collection run); name another file for the fitted map",
            )
        from .settings import _bad

        features: tuple[str, ...] = ()
        if router:
            features = names("features", FEATURES)
            check_calibrator_features(features, lambda msg: _bad("router.calibrator.features", msg))
        # T-REFINFO B5: the router fit's rows hold the candidates S6 would score, so they read the same toggle (read only
        # for the router fit, like the other router targets)
        reference_ann: bool | None = None
        reference_features: tuple[str, ...] | None = None
        reference_artifact: str | None = None
        if router:
            reference_ann = _get(_block(rtr, "router", "candidates"), "router.candidates", "reference_ann")
            if not isinstance(reference_ann, bool):
                raise _bad("router.candidates.reference_ann", f"must be a boolean, got {reference_ann!r}")
            if "reference" in rtr:
                rb = _block(rtr, "router", "reference")
                raw = _get(rb, "router.reference", "features")
                if (
                    not isinstance(raw, list | tuple)
                    or not raw
                    or len(set(raw)) != len(raw)
                    or any(n not in FEATURES for n in raw)
                ):
                    raise _bad(
                        "router.reference.features",
                        f"must be distinct names of {list(FEATURES)}, got {raw!r}",
                    )
                reference_features = tuple(raw)
                check_reference_head_features(
                    reference_features, lambda msg: _bad("router.reference.features", msg)
                )
                reference_artifact = _plain_name(rb, "router.reference", "artifact")
                if reference_artifact == _plain_name(calibrator, "router.calibrator", "artifact"):
                    raise _bad(
                        "router.reference.artifact",
                        "must differ from router.calibrator.artifact (decision 292)",
                    )
            elif reference_ann:
                raise _bad("router.candidates.reference_ann", REFERENCE_ANN_NEEDS_BLOCK)
        held_rtr = (
            {}
            if not router
            else rtr
            if held is None
            else {}
            if isinstance(held, str)
            else _block(held, "", "router")
        )
        held_present, present_problem = (
            _held_cut(held_rtr, "router", "present_p_min") if router else (None, None)
        )
        held_absent, absent_problem = (
            _held_cut(held_rtr, "router", "absent_p_max") if router else (None, None)
        )
        if router and isinstance(held, str):
            present_problem = absent_problem = held
        held_vlm: list[tuple[str, float]] = []
        held_vlm_problems: list[tuple[str, str]] = []
        if vlm:
            held_decision = (
                decision if held is None else {} if isinstance(held, str) else _block(held, "", "decision")
            )
            for key in VLM_BAND_KEYS_FLAT:
                if isinstance(held, str):
                    held_vlm_problems.append((key, held))
                    continue
                value, problem = _held_cut(held_decision, "decision", key.removeprefix("decision."))
                if value is not None:
                    held_vlm.append((key, value))
                if problem is not None:
                    held_vlm_problems.append((key, problem))
        user_file = _user_verdicts_file(fit)
        exclusions_file = _exclusions_file(fit) if vlm else None
        return cls(
            user_verdicts_file=user_file,
            vlm_label_exclusions_file=exclusions_file,
            keyword_compare=_verdict_compare(values)
            if user_file is not None
            or exclusions_file is not None
            or (
                isinstance(values.get("input"), Mapping)
                and isinstance(values["input"].get("folder_mode"), Mapping)
                and "keyword_compare" in values["input"]["folder_mode"]
            )
            else None,
            held_present_p_min=held_present,
            held_present_problem=present_problem,
            held_absent_p_max=held_absent,
            held_absent_problem=absent_problem,
            held_vlm=tuple(held_vlm),
            held_vlm_problems=tuple(held_vlm_problems),
            recall_target=fraction(decision, "decision", "recall_target"),
            interval_method=_text_in(intervals, "ground_truth.intervals", "method", METHODS),
            confidence=_number(
                intervals, "ground_truth.intervals", "confidence", lambda v: 0 < v < 1, "a number in (0, 1)"
            ),
            min_items_per_class=_int(truth, "ground_truth", "min_items_per_class", 1),
            confirm=_text_in(fit, "fit", "confirm", CONFIRM_RULES),
            seed=_int(truth, "ground_truth", "seed", 0),
            l2=_number(cal, where, "l2", lambda v: v > 0, "a number above 0"),
            max_iter=_int(cal, where, "max_iter", 1),
            tolerance=_number(cal, where, "tolerance", lambda v: v > 0, "a number above 0"),
            cv_folds=_int(cal, where, "cv_folds", 2),
            isotonic_min_per_class=_int(cal, where, "isotonic_min_per_class", 1),
            isotonic_min_block_rows=_int(cal, where, "isotonic_min_block_rows", 1),
            reliability_bins=_int(cal, where, "reliability_bins", 2),
            bootstrap_resamples=_int(cal, where, "bootstrap_resamples", 1),
            ece_max=fraction(cal, where, "ece_max"),
            features=features,
            keyword_features=names("keyword_features", KEYWORD_FEATURES) if router else (),
            top_k=_int(concepts, "concepts", "top_k", 1) if router else None,
            reference_ann=reference_ann,
            keyword_cross_rows=_text_in(
                _block(fit, "fit", "keyword_labels"), "fit.keyword_labels", "cross_concept_rows", CROSS_RULES
            )
            if router
            else None,
            router_artifact=_plain_name(calibrator, "router.calibrator", "artifact") if router else "",
            vlm_artifact=vlm_artifact,
            precision_target=fraction(rtr, "router", "precision_target") if router else None,
            candidate_recall_target=fraction(rtr, "router", "candidate_recall_target") if router else None,
            vlm_precision_present=fraction(vp, "fit.vlm_precision_min", "present") if vlm else None,
            vlm_precision_keyword=fraction(vp, "fit.vlm_precision_min", "keyword") if vlm else None,
            vlm_precision_candidate=fraction(vp, "fit.vlm_precision_min", "candidate") if vlm else None,
            vlm_kind_groups=_kind_groups(stage) if vlm else {},
            vlm_runs=_vlm_runs(fit) if vlm else (),
            vlm_collection_artifact=collection_artifact,
            reference_features=reference_features,
            reference_artifact=reference_artifact,
        )

    @classmethod
    def from_config(
        cls, config: Any, *, router: bool, vlm: bool, held: Mapping[str, Any] | str | None = None
    ) -> CalSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values), router=router, vlm=vlm, held=held)

    def held_vlm_cut(self, key: str) -> float | None:
        """The value the profile holds for the VLM band `key` (a `VLM_BAND_KEYS` entry), or None (a sentinel, an absent key
        or an unreadable value: `held_vlm_problem` tells the last)."""
        return dict(self.held_vlm).get(key)

    def held_vlm_problem(self, key: str) -> str | None:
        """Why the VLM band `key` is held as something that is not a number in (0, 1], or None."""
        return dict(self.held_vlm_problems).get(key)

    def view(self) -> dict[str, Any]:
        """Every value that changes a calibration fit result (hashed into the stage hash of each fit shard).

        Derived from the dataclass fields, so a value this class reads cannot be left out of the hash (T-022b fix round 1:
        the two artifact names were, and a renamed artifact resumed and was written under the old name). Every field is
        read by a fit shard or names the file it writes, so none is excluded. The two user-verdict fields enter only when a
        file is named (T-LABELFIX): a profile without verdicts keeps the stage hashes it had.
        """
        out = {
            f.name: list(v) if isinstance(v := getattr(self, f.name), tuple) else v
            for f in fields(self)
            if f.name
            not in (
                "user_verdicts_file",
                "keyword_compare",
                "vlm_label_exclusions_file",
                "reference_ann",
                "reference_features",
                "reference_artifact",
                "held_vlm",
                "held_vlm_problems",
            )
        }
        # fix round 1 (F5): without the VLM fit (`vlm_artifact` empty) the collection name is only the write-time guard of
        # `check_names` (run on every write, never resumed); it changes no fit result, so the router-only view keeps the
        # value it had (None) and its stage hash does not move
        if not self.vlm_artifact:
            out["vlm_collection_artifact"] = None
        # T-VLMHELD: a held VLM band value changes what the VLM fit adopts, so it is part of the stage hash, but only when
        # held (a profile without held VLM bands keeps the stage hashes it had)
        if self.held_vlm:
            out["held_vlm"] = dict(self.held_vlm)
        if self.held_vlm_problems:
            out["held_vlm_problems"] = dict(self.held_vlm_problems)
        # T-REFINFO B5: only when on, so a profile with it off keeps its fit stage hashes
        if self.reference_ann:
            out["reference_ann"] = True
        # T-REFFALLBACK: only with the block, for the same reason
        if self.reference_features is not None:
            out["reference"] = {
                "features": list(self.reference_features),
                "artifact": self.reference_artifact,
            }
        # T-KWREFIT: only when a table is named, so a profile at `file: null` keeps its stage hashes
        if self.vlm_label_exclusions_file is not None and self.keyword_compare is not None:
            out["vlm_label_exclusions"] = {
                "file": self.vlm_label_exclusions_file,
                "keyword_compare": [self.keyword_compare.normalization, self.keyword_compare.case_fold],
            }
        if self.user_verdicts_file is not None and self.keyword_compare is not None:
            out["user_verdicts"] = {
                "file": self.user_verdicts_file,
                "keyword_compare": [self.keyword_compare.normalization, self.keyword_compare.case_fold],
            }
        if self.keyword_compare is not None and self.keyword_compare != Compare("NFC", True):
            out["keyword_compare"] = [self.keyword_compare.normalization, self.keyword_compare.case_fold]
        return out


def overlay_view(overlay: Path, project_root: Path) -> Mapping[str, Any] | str:
    """The values the reload of `overlay` checks (`router_bands` included): `load_profile(overlay)`, the loader and merge
    `write_overlay` reloads with, never the `--profile` file, which need not extend the overlay. Returns the reason instead
    when it does not load, so the router fit is `not_run` with it rather than run against a guessed bound."""
    from curation.profile import ProfileError, load_profile, thaw

    try:
        return dict(thaw(load_profile(overlay, project_root=project_root).values))
    except ProfileError as exc:
        return f"the overlay {overlay.name} does not load, so the held band cuts cannot be read: {exc}"


def _held_cut(block: Mapping[str, Any], path: str, key: str) -> tuple[float | None, str | None]:
    """(value, problem) of a band cut the profile holds, `block` being the mapping at `path` (`router`, `decision`). A
    sentinel or an absent key is not held; a number in (0, 1] is the bound; anything else cannot be read, and the caller
    refuses the cut that needs the bound instead of guessing one. The problem names the full key (`path.key`)."""
    raw = block.get(key)
    if raw is None or isinstance(raw, Sentinel):
        return None, None
    if isinstance(raw, bool) or not isinstance(raw, int | float) or not 0 < raw <= 1:
        return None, f"{path}.{key} is held as {raw!r}, which is not a number in (0, 1]"
    return float(raw), None


def _kind_groups(stage: Mapping[str, Any]) -> dict[str, str]:
    from .settings import _bad

    block = _block(stage, "vlm.stage", "calibration_kinds")
    out: dict[str, str] = {}
    for kind in (KIND_OWN, KIND_CANDIDATE, KIND_KEYWORD):
        value = _get(block, "vlm.stage.calibration_kinds", kind)
        if not isinstance(value, str) or not value.strip():
            raise _bad(
                f"vlm.stage.calibration_kinds.{kind}", f"must be a non-empty group name, got {value!r}"
            )
        out[kind] = value
    return out


class VlmRunEntry(NamedTuple):
    """One `fit.vlm_runs` entry: the run's id, its data root (None: the profile's own) and its S7 chunk set (None: the
    unnamed `vlm/N` layout; a name: the chunks `vlm.stage.chunk_set` wrote under `vlm/<name>/N`)."""

    id: str
    data_root: str | None
    chunk_set: str | None


def _vlm_runs(fit: Mapping[str, Any]) -> tuple[VlmRunEntry, ...]:
    """`fit.vlm_runs`: the collection runs the VLM fit reads, one entry per run: a distinct id, a data root (None: the
    profile's own) and a chunk set (required, None allowed). Two entries may not name one (data root, chunk set) pair (the
    same chunks would be read twice); one data root may hold several runs under different sets (T-VLMFITID)."""
    from curation.vlm.chunk_sets import chunk_set_problem

    from .settings import _bad

    raw = _get(fit, "fit", "vlm_runs")
    if not isinstance(raw, list | tuple) or not raw:
        raise _bad("fit.vlm_runs", "must be a non-empty list of {id, data_root, chunk_set} entries")
    out: list[VlmRunEntry] = []
    for i, item in enumerate(raw):
        where = f"fit.vlm_runs[{i}]"
        if not isinstance(item, Mapping) or set(item) != {"id", "data_root", "chunk_set"}:
            raise _bad(where, f"must hold exactly id, data_root and chunk_set, got {item!r}")
        run_id, root, chunk_set = item["id"], item["data_root"], item["chunk_set"]
        problem = chunk_set_problem(chunk_set)
        if problem is not None:
            raise _bad(f"{where}.chunk_set", problem)
        if not isinstance(run_id, str) or not run_id.strip():
            raise _bad(f"{where}.id", f"must be a non-empty text, got {run_id!r}")
        if root is not None and (not isinstance(root, str) or not root.strip()):
            raise _bad(
                f"{where}.data_root",
                f"must be null (the profile's data root) or a non-empty location, got {root!r}",
            )
        out.append(VlmRunEntry(run_id, root, chunk_set))
    if len({e.id for e in out}) != len(out):
        raise _bad("fit.vlm_runs", f"run ids must be distinct, got {[e.id for e in out]!r}")
    places = [(e.data_root, e.chunk_set) for e in out]
    if len(set(places)) != len(places):
        raise _bad(
            "fit.vlm_runs",
            "two entries name one data root and chunk set: the same chunks would be read twice",
        )
    return tuple(out)


def _user_verdicts_file(fit: Mapping[str, Any]) -> str | None:
    """`fit.user_verdicts.file`: a plain name of the verdict table under the data root, or null / the block left out (none)."""
    from .settings import _bad

    block = fit.get("user_verdicts")
    if block is None:
        return None
    if not isinstance(block, Mapping) or set(block) != {"file"}:
        raise _bad("fit.user_verdicts", f"must hold exactly `file`, got {block!r}")
    if block["file"] is None:
        return None
    return _plain_name(block, "fit.user_verdicts", "file")


def _exclusions_file(fit: Mapping[str, Any]) -> str | None:
    """`fit.vlm_label_exclusions.file`: a plain name of the exclusion table under the data root, or null (none). The block
    is required (never defaulted): a profile that leaves it out is refused."""
    from .settings import _bad

    block = _get(fit, "fit", "vlm_label_exclusions")
    if not isinstance(block, Mapping) or set(block) != {"file"}:
        raise _bad("fit.vlm_label_exclusions", f"must hold exactly `file`, got {block!r}")
    if block["file"] is None:
        return None
    return _plain_name(block, "fit.vlm_label_exclusions", "file")


def _verdict_compare(values: Mapping[str, Any]) -> Compare:
    from .settings import _bad

    try:
        return compare_of(values)
    except UserVerdictError as exc:
        raise _bad("input.folder_mode.keyword_compare", str(exc)) from exc


def _plain_name(block: Mapping[str, Any], path: str, key: str) -> str:
    from .settings import _bad

    value = _get(block, path, key)
    if not isinstance(value, str) or not value or "/" in value or "\\" in value or value in (".", ".."):
        raise _bad(f"{path}.{key}", f"must be a plain file name directly under the data root, got {value!r}")
    return value
