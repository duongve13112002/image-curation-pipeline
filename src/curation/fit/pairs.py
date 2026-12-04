"""The labelled pairs of the calibration fits (T-022b): (image, concept) pairs for S6 and (call, concept or keyword) rows for
S7, joined to the gold answer key. Pure functions of plain rows (what `to_pylist` returns), tested without stores.

Labels (R-007: gold and construction only, no teacher or silver label is read):
- present: every keyword of the concept is a tag the key supports for the image (`known_present_tags`, `expected_tags`);
- unknown (excluded, counted): a keyword is in `unknown_tags` (gold cannot judge it), or only some keywords are supported;
- own-folder negative (T-KWLEAK): the image sits in folder A but the key supports another folder's tags (`wrong_folder`,
  `merged_folders`) and lists A's other keywords only as `unknown_tags`. S6 still scores the image against A as its own
  concept, so those rows are the negatives of the S6-time population. Gold never says "absent" for them: the row is labelled
  absent under the **pessimistic assumption** that an unknown tag is not visible (a sibling topic that is in fact visible is
  counted wrong, so a false-accept rate measured on these rows is an upper bound). They get their own roles
  (`own_wrong_folder`, `keyword_own_wrong_folder`) and counts, and the fit reports the assumption;
- absent: **a construction negative**: the concept shares no keyword with what the key supports or cannot judge for the
  image, that is, a concept of another gold folder. Gold never says "absent"; the evidence report states this assumption.

Keyword rows with agent labels (T-022d, decision 182, only when the caller passes `KeywordVerdicts`): gold says every image of a
multi-keyword folder shows all of the folder's keywords (decision 81), so it has no negative of the form "this own-folder keyword
is not visible here". The agent labels give those. Then, per keyword row: an own-folder keyword of a multi-keyword folder takes
the agent's label (an image or keyword the agents did not label is dropped and counted, never given gold's "visible"); an
own-folder keyword of a single-keyword folder keeps gold's label; a keyword of another concept is a construction negative (kept or
dropped by `cross_concept_rows`) unless its text is one the agents judged for that image. `is_own` is then set honestly: true for
the own-folder rows, false for the cross rows (S6 scores only the own concept's keywords, so it passes true); the keyword head
does not read `is_own` any more (a flag that is 1 for every row S6 scores carries the label at fit time). Without verdicts the
labels are built from gold and construction alone, and a keyword of another concept still gets the role `keyword_cross` so the
own-folder population stays separable.
"""

from __future__ import annotations

import dataclasses
import json
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from curation.ground_truth.keywords import Compare
from curation.router.run import concept_pairs, feature_row
from curation.vlm.stage_calibration import IMAGE_SOURCE_ORIGINAL, Key

from .errors import FitInputError
from .inputs import STATUS_OK, files_by_occurrence, occurrence, split_of
from .label_exclusions import REASON_TEST, REASON_USER_WINS, USED, VlmLabelExclusions
from .result import TEST
from .user_verdicts import (
    LABEL_SOURCE,
    PRIOR_CONSTRUCTION,
    PRIOR_GOLD,
    PRIOR_UNKNOWN,
    PRIOR_WRONG_FOLDER,
    ScenarioVerdicts,
)

Row = Mapping[str, Any]
GOLD_CERTAINTY = (
    "gold_exact",
    "gold_partial",
)  # protocol-bound: `labels_gt.label_certainty` of an untouched gold image
SCORER, KEYWORD_SCORER = "scorer", "keyword_scorer"  # protocol-bound: the S7 roles
KIND_OWN, KIND_CANDIDATE, KIND_KEYWORD = (
    "own",
    "candidate",
    "keyword",
)  # protocol-bound: `vlm_calls.request_kind`
CONCEPT_HEAD, KEYWORD_HEAD = "concept", "keyword"  # protocol-bound: the heads of router_calibrator.v0
# protocol-bound (T-REFFALLBACK, decision 292): the rows of the reference head (`router_reference_calibrator.v0`), the
# pairs whose concept has references, in `router.reference.features` order
REFERENCE_HEAD = "reference_concept"
KIND_KEYWORD_OWN_AGENT, KIND_KEYWORD_OWN_GOLD, KIND_KEYWORD_CROSS = (
    "keyword_own_agent",
    "keyword_own_gold",
    "keyword_cross",
)  # protocol-bound: the roles of keyword rows when agent keyword labels are joined (T-022d)
KIND_OWN_WRONG_FOLDER, KIND_KEYWORD_OWN_WRONG_FOLDER = (
    "own_wrong_folder",
    "keyword_own_wrong_folder",
)  # protocol-bound: own-folder rows of an image the key places elsewhere, labelled absent (pessimistic, T-KWLEAK)
# the rows S6 scores: the own concept of an image and its keywords; the rest are construction rows of other concepts
CONCEPT_OWN_ROLES = (KIND_OWN, KIND_OWN_WRONG_FOLDER)
KEYWORD_AGENT_ROLES = (KIND_KEYWORD_OWN_AGENT, KIND_KEYWORD_OWN_GOLD)  # present only with agent labels
KEYWORD_OWN_ROLES = (
    KIND_KEYWORD,
    KIND_KEYWORD_OWN_AGENT,
    KIND_KEYWORD_OWN_GOLD,
    KIND_KEYWORD_OWN_WRONG_FOLDER,
)
CROSS_KEEP, CROSS_DROP = "keep", "drop"  # protocol-bound: values of `fit.keyword_labels.cross_concept_rows`
CROSS_RULES = (CROSS_KEEP, CROSS_DROP)


# protocol-bound: matches the default `input.folder_mode.keyword_compare` for unit callers without `CalSettings`
DEFAULT_KEYWORD_COMPARE = Compare("NFC", True)


def _fold(word: str, truth: ImageTruth) -> str:
    return truth.compare.fold(word)


def _folded_set(words: Iterable[str], truth: ImageTruth) -> frozenset[str]:
    return frozenset(truth.compare.fold(w) for w in words)


def _judged_lookup(
    judged: Mapping[str, bool | None], word: str, truth: ImageTruth
) -> tuple[bool, bool | None]:
    if word in judged:
        return True, judged[word]
    target = _fold(word, truth)
    matches = [v for k, v in judged.items() if _fold(k, truth) == target]
    if not matches:
        return False, None
    distinct = set(matches)
    return True, next(iter(distinct)) if len(distinct) == 1 else None


@dataclass(frozen=True)
class ImageTruth:
    split: str
    folder: str
    present: frozenset[str]
    unknown: frozenset[str]
    group: str = (
        ""  # the answer key's `split_group` (a keyword component): the unit the folds of T-FITCV never split
    )
    production: bool = False
    outcome: str | None = None
    forbidden: frozenset[str] = frozenset()
    compare: Compare = field(default=DEFAULT_KEYWORD_COMPARE, repr=False, compare=False)


def _production_inconsistent(truth: ImageTruth) -> bool:
    present = _folded_set(truth.present, truth)
    unknown = _folded_set(truth.unknown, truth)
    return bool(
        (truth.outcome == "no_match" and present)
        or (present & unknown)
        or (truth.outcome is not None and truth.outcome in truth.forbidden)
    )


def production_concept_label(keywords: Sequence[str], truth: ImageTruth, *, own: bool) -> bool | None:
    """Use only the manifest's label for this occurrence's own concept."""
    kw = _folded_set(keywords, truth)
    present = _folded_set(truth.present, truth)
    unknown = _folded_set(truth.unknown, truth)
    if not own or truth.outcome is None or not kw or kw & unknown or _production_inconsistent(truth):
        return None
    if truth.outcome == "no_match":
        return False
    if kw <= present:
        return True
    return None


def label_concept(keywords: Sequence[str], truth: ImageTruth) -> bool | None:
    """True, False (construction negative) or None (unknown or partial: left out and counted)."""
    kw = _folded_set(keywords, truth)
    present = _folded_set(truth.present, truth)
    unknown = _folded_set(truth.unknown, truth)
    if not kw or kw & unknown:
        return None
    if kw <= present:
        return True
    return None if kw & present else False


def own_wrong_folder(keywords: Sequence[str], truth: ImageTruth) -> bool:
    """The image's own folder holds keywords the key cannot judge and none it supports: the key places the image elsewhere."""
    kw = _folded_set(keywords, truth)
    present = _folded_set(truth.present, truth)
    unknown = _folded_set(truth.unknown, truth)
    return bool(kw & unknown) and not kw & present


def label_keyword(keyword: str, truth: ImageTruth) -> bool | None:
    k = _fold(keyword, truth)
    if k in _folded_set(truth.unknown, truth):
        return None
    return k in _folded_set(truth.present, truth)


def _truth_identity(item: ImageTruth) -> tuple[Any, ...]:
    return (
        item.split,
        item.folder,
        _folded_set(item.present, item),
        _folded_set(item.unknown, item),
        item.group,
        item.production,
        item.outcome,
        _folded_set(item.forbidden, item),
        item.compare,
    )


def truth_of(
    scenario_id: str,
    labels: Iterable[Row],
    files: Iterable[Row],
    *,
    production: bool = False,
    compare: Compare | None = None,
) -> tuple[dict[str, ImageTruth], dict[str, int]]:
    """Per decoded gold content of one scenario: its split, folder and the tags the key supports or cannot judge. A
    content named twice with different tags is dropped (counted), never guessed."""
    by_occ = files_by_occurrence(files)
    truth: dict[str, ImageTruth] = {}
    dropped: set[str] = set()
    counts: Counter[str] = Counter()
    tag_compare = DEFAULT_KEYWORD_COMPARE if compare is None else compare
    for row in labels:
        if (
            row["tier"] != "gold"
            or row["annotator"] != "user"
            or row["label_certainty"] not in GOLD_CERTAINTY
        ):
            continue
        f = by_occ.get(occurrence(row))
        if f is None:
            raise FitInputError(
                f"S0 `files` has no row for {occurrence(row)}: the decode pass did not list this scenario crawl"
            )
        content = f.get("content_id")
        if f["status"] != STATUS_OK or content is None:
            counts["not_decoded"] += 1
            continue
        item = ImageTruth(
            split_of(row),
            str(f["folder"]),
            frozenset(row["known_present_tags"]) | frozenset(row["expected_tags"]),
            frozenset(row["unknown_tags"]),
            str(row.get("split_group") or ""),
            production,
            row.get("expected_outcome") if production else None,
            frozenset(row.get("forbidden_outcomes") or ()) if production else frozenset(),
            tag_compare,
        )
        if content in dropped:
            continue
        if content in truth and _truth_identity(truth[content]) != _truth_identity(item):
            del truth[content]
            dropped.add(content)
            counts["conflicting_labels"] += 1
        else:
            truth.setdefault(content, item)
    counts["images"] = len(truth)
    return truth, dict(counts)


@dataclass(frozen=True)
class KeywordVerdicts:
    """The agent keyword labels of the scenarios being fitted, by decoded content: keyword text -> True (visible), False (not
    visible) or None (judged but excluded: unsure, judges differ, too few judges). `cross_concept_rows` is the profile's rule."""

    by_content: Mapping[str, Mapping[str, bool | None]]
    cross_concept_rows: str


def keyword_verdicts(
    scenario_id: str,
    labels: Iterable[Row],
    excluded: Iterable[Row],
    files: Iterable[Row],
    truth: Mapping[str, ImageTruth],
) -> tuple[dict[str, dict[str, bool | None]], dict[str, int]]:
    """The agent labels of one scenario joined to its decoded gold contents. Every label must name a gold image of the scenario
    in its own split and one of the keywords gold lists for it (a label of another build or split is refused: the judgments
    belong to another run). A content named by several occurrences with different values, or by a label and an exclusion, gets
    None (counted), never a guess."""
    by_occ = files_by_occurrence(files)
    seen: dict[str, dict[str, set[bool | None]]] = {}
    counts: Counter[str] = Counter()
    for rows, positive in ((labels, True), (excluded, False)):
        for r in rows:
            if r["source_id"] != scenario_id:
                continue
            key = (r["source_id"], r["relative_path"])
            f = by_occ.get(key)
            if f is None:
                raise FitInputError(
                    f"keyword label for {key} is not in the S0 files of scenario {scenario_id!r}: the judgments belong "
                    "to another build; export and judge again"
                )
            content = f.get("content_id")
            if f["status"] != STATUS_OK or content is None:
                counts["keyword_not_decoded"] += 1
                continue
            if r["content_id"] != content:
                raise FitInputError(
                    f"keyword label for {key} was judged on image content {r['content_id']!r} but S0 now has "
                    f"{content!r} at that path: the image was replaced after the judging; export and judge again"
                )
            item = truth.get(content)
            if item is None:
                counts["keyword_without_gold_truth"] += 1
                continue
            if item.split != r["split"]:
                raise FitInputError(
                    f"keyword label for {key} says split {r['split']!r} but gold has {item.split!r}: the judgments "
                    "belong to another build; export and judge again"
                )
            if _fold(r["keyword"], item) not in _folded_set(item.present, item):
                raise FitInputError(
                    f"keyword label for {key} names {r['keyword']!r}, which gold does not list for the image"
                )
            value: bool | None = (r["value"] == "visible") if positive else None
            seen.setdefault(content, {}).setdefault(r["keyword"], set()).add(value)
    out: dict[str, dict[str, bool | None]] = {}
    for content, words in seen.items():
        out[content] = {}
        for word, values in words.items():
            if len(values) > 1:
                counts["keyword_conflicting_occurrences"] += 1
                out[content][word] = None
            else:
                out[content][word] = next(iter(values))
    counts["keyword_labelled_images"] = len(out)
    return out, dict(counts)


@dataclass(frozen=True)
class PairRow:
    scenario: str
    content_id: str
    split: str
    head: str  # concept | keyword
    role: str  # own | candidate | keyword (or keyword_own_agent | keyword_own_gold | keyword_cross with agent labels)
    ordinal: int
    keyword_index: int | None
    features: tuple[float, ...]  # in the head's feature order, NaN for a null
    proto: float | None  # the own prototype cosine (own pairs only): the second signal of `absent`
    label: bool
    group: str = ""  # `ImageTruth.group` of the image (T-FITCV: the folds and the group weights read it)
    concept_key: str = (
        ""  # what the pair asks about, free of the scenario's ordinal (T-FITCV: `fit.replicated_rows`)
    )
    label_source: str = (
        ""  # T-LABELFIX: `user_verdict` when a user verdict set the label, else empty (left out of digests)
    )


def concept_key_of(keywords: Sequence[str], keyword_index: int | None, occurrence: int) -> str:
    """What a pair asks about, free of the scenario's concept ordinal (`fit.replicated_rows: once` keys on it): the concept's
    keywords, the keyword's position (keyword pairs), and `occurrence`, the rank of this concept among the concepts of its
    scenario with the same keywords, so two such concepts of one scenario stay two pairs."""
    return json.dumps(
        {"keywords": list(keywords), "keyword_index": keyword_index, "occurrence": occurrence},
        ensure_ascii=False,
    )


def router_pairs(
    scenario_id: str,
    truth: Mapping[str, ImageTruth],
    concepts: Sequence[Row],
    score_rows: Iterable[Row],
    keyword_rows: Iterable[Row],
    *,
    features: Sequence[str],
    keyword_features: Sequence[str],
    top_k: int,
    n_keyword_texts: int,
    verdicts: KeywordVerdicts | None = None,
    concept_verdicts: Mapping[tuple[str, str], bool | None] | None = None,
    user: ScenarioVerdicts | None = None,
    reference_rows: Iterable[Row] | None = None,
    reference_ann: bool = False,
    reference_contents: Collection[str] = frozenset(),
    reference_features: Sequence[str] | None = None,
) -> tuple[list[PairRow], dict[str, int]]:
    """The own pair and the top-K candidate pairs of every labelled image, and its keyword pairs, with the features S6 would
    hand its calibrator (the same `feature_row`, the same index rules as `router/run.py` `_own_features`). `verdicts` are the
    agent keyword labels of T-022d (module docstring); `None` builds the keyword rows from gold and construction alone. `user`
    (T-LABELFIX) holds the user's sight verdicts of this scenario: they come first, over gold, construction and agent labels
    (a present verdict gives a present row, an absent one a gold-absent row, `unsure` leaves the row out; all counted).
    `reference_features` (decision 292): a concept pair whose concept has references becomes a `REFERENCE_HEAD` row with
    these features (the caller keeps only those rows from such a call; the no-reference rows come from a call without)."""
    by_ordinal = {int(c["concept_ordinal"]): c for c in concepts}
    ordinal_of = {c["folder"]: int(c["concept_ordinal"]) for c in concepts}
    n_concepts = len(by_ordinal)
    occurrence: dict[int, int] = {}  # ordinal -> how many lower ordinals hold the same keywords
    seen_words: Counter[tuple[str, ...]] = Counter()
    for o in sorted(by_ordinal):
        words_of = tuple(by_ordinal[o]["keywords"])
        occurrence[o] = seen_words[words_of]
        seen_words[words_of] += 1
    out: list[PairRow] = []
    counts: Counter[str] = Counter()
    seen: set[str] = set()

    def add(
        content: str,
        item: ImageTruth,
        role: str,
        ordinal: int,
        feats: list[float],
        proto: float | None,
        head: str = CONCEPT_HEAD,
    ) -> None:
        words = by_ordinal[ordinal]["keywords"]
        label = (
            production_concept_label(words, item, own=ordinal == ordinal_of.get(item.folder))
            if item.production
            else label_concept(words, item)
        )
        wrong = not item.production and role == KIND_OWN and label is None and own_wrong_folder(words, item)
        key = concept_key_of(words, None, occurrence[ordinal])
        source = ""
        hit = user.lookup(content, words) if user is not None else None
        applied = False
        if user is not None and hit is not None:
            prior = (
                PRIOR_GOLD
                if label is True
                else PRIOR_CONSTRUCTION
                if label is False
                else PRIOR_WRONG_FOLDER
                if wrong
                else PRIOR_UNKNOWN
            )
            if hit.value is None:
                counts["user_verdict_unsure"] += 1
                return
            applied = user.note(counts, hit, hit.value, prior, content, words)
        if hit is not None and hit.value is not None and applied:
            if concept_verdicts is not None and (content, key) in concept_verdicts:
                counts["agent_concept_verdict_superseded"] += 1
            if not hit.value and wrong:
                role = KIND_OWN_WRONG_FOLDER  # keeps its place in S6's own population; its label is now gold
            label, source = hit.value, LABEL_SOURCE
        elif wrong:
            role, label = (
                KIND_OWN_WRONG_FOLDER,
                False,
            )  # pessimistic: unknown counts as absent (module docstring)
            counts[KIND_OWN_WRONG_FOLDER] += 1
        if label is None:
            counts[f"{role}_unknown_or_partial"] += 1
            return
        if (
            not applied
            and role == KIND_CANDIDATE
            and label is False
            and concept_verdicts is not None
            and (content, key) in concept_verdicts
        ):
            label = concept_verdicts[(content, key)]
            if label is None:
                counts["concept_verdict_excluded"] += 1
                return
            counts["concept_verdict_positive" if label else "concept_verdict_negative"] += 1
        out.append(
            PairRow(
                scenario_id,
                content,
                item.split,
                head,
                role,
                ordinal,
                None,
                tuple(feats),
                proto,
                label,
                item.group,
                key,
                source,
            )
        )

    refs: dict[str, Row] | None = None
    if reference_rows is not None:
        refs = {}
        for r in reference_rows:
            refs.setdefault(r["content_id"], r)  # the first per content, as S6 does
    for row in score_rows:
        content = row["content_id"]
        item = truth.get(content)
        if item is None:
            counts["scored_without_label"] += 1
            continue
        if content in seen:  # one row per S2 shard that holds the content: the first is used (as S6 does)
            continue
        seen.add(content)
        if content in reference_contents:
            # T-REFINFO B5: G bans every reference content from the scenario's rows; one here would score a reference
            # against itself, so the fit refuses instead of learning from a leak
            raise FitInputError(
                f"scenario {scenario_id!r}: labelled content {content} is a reference image of the source (leak)"
            )
        ref_row = None if refs is None else refs.get(content)
        if refs is not None and ref_row is None:
            raise FitInputError(
                f"scenario {scenario_id!r}: reference_scores has no row for content {content}"
            )
        own = ordinal_of.get(item.folder)
        # the one code path of S6 (`router/run.py::concept_pairs`): own pair, text top-K and reference ANN candidates
        pairs = concept_pairs(
            tuple(features),
            row,
            ref_row,
            own,
            n=n_concepts,
            top_k=top_k,
            reference_ann=reference_ann,
            ref_features=None if reference_features is None else tuple(reference_features),
        )
        if pairs.own is not None:
            assert own is not None
            head = REFERENCE_HEAD if pairs.own_ref else CONCEPT_HEAD
            add(content, item, KIND_OWN, own, pairs.own[0], pairs.own[1], head)
        elif own is None:
            counts["folder_without_concept"] += 1
        for cid, feats, _score in pairs.candidates:
            head = REFERENCE_HEAD if cid in pairs.ref_candidates else CONCEPT_HEAD
            add(content, item, KIND_CANDIDATE, cid, feats, None, head)
    seen_kw: set[tuple[str, int, int]] = set()
    for r in keyword_rows:
        content, ordinal, k = r["content_id"], int(r["concept_ordinal"]), int(r["keyword_index"])
        item = truth.get(content)
        if item is None or (content, ordinal, k) in seen_kw:
            continue
        seen_kw.add((content, ordinal, k))
        words = by_ordinal[ordinal]["keywords"] if ordinal in by_ordinal else []
        if not 0 <= k < len(words):
            counts["keyword_index_out_of_range"] += 1
            continue
        word = words[k]
        role, own_row, label, source = KIND_KEYWORD, True, None, ""
        in_own_folder = ordinal == ordinal_of.get(item.folder)
        word_f = _fold(word, item)
        present_f = _folded_set(item.present, item)
        unknown_f = _folded_set(item.unknown, item)
        hit = user.lookup(content, [word]) if user is not None else None
        applied = False
        if user is not None and hit is not None:
            gold = label_keyword(word, item)
            wrong = in_own_folder and word_f in unknown_f
            prior = (
                PRIOR_GOLD
                if gold is True
                else PRIOR_WRONG_FOLDER
                if wrong
                else PRIOR_CONSTRUCTION
                if gold is False
                else PRIOR_UNKNOWN
            )
            if hit.value is None:
                counts["user_verdict_unsure"] += 1
                continue
            applied = user.note(counts, hit, hit.value, prior, content, [word])
        if item.production:
            if (
                not in_own_folder
                or item.outcome is None
                or word_f in unknown_f
                or word_f not in present_f
                or _production_inconsistent(item)
            ):
                counts["keyword_unknown"] += 1
                continue
            label = True
        elif hit is not None and hit.value is not None and applied:
            if verdicts is not None and _judged_lookup(verdicts.by_content.get(content, {}), word, item)[0]:
                counts["agent_keyword_label_superseded"] += 1
            label, source = hit.value, LABEL_SOURCE
            wrong = in_own_folder and word_f in unknown_f
            own_row = True if verdicts is None else in_own_folder
            if not in_own_folder:
                role = KIND_KEYWORD_CROSS
            elif not label and wrong:
                role = KIND_KEYWORD_OWN_WRONG_FOLDER
        elif in_own_folder and word_f in unknown_f:
            role, label = KIND_KEYWORD_OWN_WRONG_FOLDER, False  # pessimistic: unknown counts as absent
            counts[KIND_KEYWORD_OWN_WRONG_FOLDER] += 1
        elif verdicts is None:
            if not in_own_folder:
                role = KIND_KEYWORD_CROSS
        else:
            own_row = in_own_folder
            judged = verdicts.by_content.get(content, {})
            judged_hit, judged_val = _judged_lookup(judged, word, item)
            if own_row and len(words) > 1:
                role = KIND_KEYWORD_OWN_AGENT
                if not judged_hit:
                    counts["keyword_own_not_judged"] += 1
                    continue
                if judged_val is None:
                    counts["keyword_agent_excluded"] += 1
                    continue
                label = judged_val
            elif own_row:
                role = KIND_KEYWORD_OWN_GOLD
            else:
                role = KIND_KEYWORD_CROSS
                if verdicts.cross_concept_rows == CROSS_DROP:
                    counts["keyword_cross_dropped"] += 1
                    continue
                if judged_hit:  # the agents judged this very text for the image: one label, theirs
                    counts["keyword_cross_text_judged"] += 1
                    continue
        if label is None:
            label = label_keyword(word, item)
        if label is None:
            counts["keyword_unknown"] += 1
            continue
        feats = feature_row(
            tuple(keyword_features),
            rank=r["rank"],
            n=n_keyword_texts,
            z=r["z"],
            margin=None,
            proto=None,
            own=own_row,
        )
        out.append(
            PairRow(
                scenario_id,
                content,
                item.split,
                KEYWORD_HEAD,
                role,
                ordinal,
                k,
                tuple(feats),
                None,
                label,
                item.group,
                concept_key_of(words, k, occurrence[ordinal]),
                source,
            )
        )
    counts["pairs"] = len(out)
    return out, dict(counts)


# ---- S7 answers ---------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class RoleIdentity:
    """What the calibration key takes from the profile for one role (the rest comes from the answer's own row)."""

    prompt_id: str
    revision: str | None
    image_max_side: int | None
    mode: str  # the role's configured scoring mode (the cuts are fitted on that mode's calibration only)
    # fix round 1 (F4): every mode S7 expects the role's answers to carry (`vlm.answer_modes.expected_modes_of`, as S7's
    # start check under `adjudicate`); the fit adopts a file only when each has its own fitted entry
    answer_modes: tuple[str, ...]
    request_identity: str


POP_GOLD, POP_CONSTRUCTION, POP_OWN_WRONG_FOLDER, POP_USER_VERDICT = (
    "gold",
    "construction",
    "own_wrong_folder",
    LABEL_SOURCE,
)  # protocol-bound: where a VLM row's label comes from (gold present; construction negative; pessimistic own-folder negative;
# a user's sight verdict, T-LABELFIX)


@dataclass(frozen=True)
class VlmRow:
    source_id: str
    content_id: str
    split: str
    role: str
    kind: str
    key: Key
    raw: float
    label: bool
    # T-VLMKINDS: where the label comes from, the occurrence (for messages), and the question's own identity: the answer
    # store's key of the request (`vlm_calls.ask_key`, written by S7 with the function that keys the store)
    population: str = POP_GOLD
    relative_path: str = ""
    words: tuple[str, ...] = ()
    keyword: str | None = None
    ask_key: str = ""

    def identity(self) -> tuple[str, str]:
        """What the same question has in common in two runs, WITHIN one request kind: (ask_key, kind). The ask_key is the
        prompt text, with the concept's description and sibling keywords, the content and its preparation, the role and
        backend identity; never a rebuilt part of it (a rebuild that leaves out the description would call two paid
        questions one). The occurrence (source, path) is not part of it: the copies of a gold image in several scenarios are
        one image asked one question once. The kind is part of it because the calibration population is per kind
        (`vlm.stage.calibration_kinds`): one stored answer is a valid sample of every kind it was asked as (own in one
        scenario, candidate in another), and the kinds are fitted apart, so it counts once per kind and never once in all
        (T-VLMFITID; counted by ask_key alone the kind counts followed the order of the runs). Two different ask_keys stay
        two rows."""
        return (self.ask_key, self.kind)


def calibration_key_of(
    role: RoleIdentity, scoring_mode: str, provider: str, model_id: str, group: str
) -> Key:
    """The exact key of `vlm/stage.py` `calibration_key` (a test pins the equality); `group` is the calibration group of the
    request kind (`vlm.stage.calibration_kinds`)."""
    return (
        scoring_mode,
        provider,
        model_id,
        role.revision,
        role.prompt_id,
        role.image_max_side,
        IMAGE_SOURCE_ORIGINAL,
        role.request_identity,
        group,
    )


def vlm_rows(
    calls: Iterable[Row],
    truth: Mapping[str, Mapping[str, ImageTruth]],
    keywords_of: Mapping[tuple[str, int], Sequence[str]],
    roles: Mapping[str, RoleIdentity],
    kind_groups: Mapping[str, str],
    user: Mapping[str, ScenarioVerdicts] | None = None,
    exclusions: VlmLabelExclusions | None = None,
    *,
    folders_of: Mapping[tuple[str, int], str] | None = None,
) -> tuple[list[VlmRow], dict[str, int]]:
    """The raw `P_present` of every answered call with its label, keyed like S7's calibration entry (the key's last field is
    the request kind's calibration group, `kind_groups`).

    A user's sight verdict (`user`, by scenario id; T-LABELFIX) comes first: it sets the label of the call whatever gold,
    construction or the pessimistic assumption said (population `user_verdict`); `unsure` leaves the call out, counted.

    T-KWREFIT (decisions 552, 561): a keyword call that `exclusions` names (scenario, image, kind, folded keyword) is left
    out, counted `excluded_ground_truth_error` (and by the population it would have had), unless a user verdict judged the
    same pair (the verdict wins) or the image is on the `test` split (never corrected; counted `vlm_label_exclusion_test_kept`).

    Labels: gold present, or a construction negative (a concept or keyword the key neither supports nor cannot judge for
    the image), or, for an own-concept or own-keyword request about the image's own folder that the key places elsewhere
    (`own_wrong_folder`), the pessimistic negative of the module docstring (population `own_wrong_folder`, counted apart:
    a false-accept rate measured on it is an upper bound). A keyword of another concept asked by a calibration probe is a
    construction negative under the same assumption as a candidate row: gold never says absent.

    Refused (`FitInputError`): a call with a calibrated `p_present` (the run was not a collection run: its answers went
    through a real map, and a fit on them would calibrate a calibration), and a call whose prompt is not its role's."""
    out: list[VlmRow] = []
    counts: Counter[str] = Counter()
    for c in calls:
        if c["p_present"] is not None:
            raise FitInputError(
                f"stage S7 (vlm_calls): call {c['call_id']} has a calibrated p_present: the rows are not from a "
                "collection run (a real calibration was applied); fit on the raw answers of a collection run"
            )
        if c["raw_p_present"] is None:
            counts["no_raw_probability"] += 1
            continue
        ask_key = c.get("ask_key")
        if not ask_key:
            raise FitInputError(
                f"stage S7 (vlm_calls): call {c['call_id']} has no ask_key: the chunk was written before the column existed "
                "(vlm_stage.v5). Run S7 again on that data root: the stage hash changed, so the chunks are rebuilt from the "
                "answer store and no request is sent (a stored answer is never asked again)"
            )
        kind = c["request_kind"]
        role_name = KEYWORD_SCORER if kind == KIND_KEYWORD else SCORER
        role = roles[role_name]
        if c["prompt_id"] != role.prompt_id:
            raise FitInputError(
                f"stage S7 (vlm_calls): call {c['call_id']} used prompt {c['prompt_id']!r}, the profile's "
                f"role {role_name!r} names {role.prompt_id!r}: another prompt is another calibration key"
            )
        item = truth.get(c["source_id"], {}).get(c["content_id"])
        words = keywords_of.get((c["concept_source_id"], int(c["concept_ordinal"])))
        if item is None or words is None:
            counts["without_label"] += 1
            continue
        own_folder = c["concept_source_id"] == c["source_id"] and c["concept_folder"] == item.folder
        if item.production:
            own_folder = (
                own_folder
                and folders_of is not None
                and folders_of.get((c["concept_source_id"], int(c["concept_ordinal"]))) == item.folder
            )
        keyword: str | None = None
        population = POP_GOLD
        if item.production and kind == KIND_KEYWORD:
            k = c["keyword_index"]
            keyword = words[k] if k is not None and 0 <= k < len(words) else None
            label = (
                True
                if own_folder
                and item.outcome is not None
                and not _production_inconsistent(item)
                and keyword is not None
                and label_keyword(keyword, item) is True
                else None
            )
        elif item.production:
            label = production_concept_label(words, item, own=own_folder)
        elif kind == KIND_KEYWORD:
            k = c["keyword_index"]
            keyword = words[k] if k is not None and 0 <= k < len(words) else None
            label = None if keyword is None else label_keyword(keyword, item)
            if keyword is not None and own_folder and _fold(keyword, item) in _folded_set(item.unknown, item):
                label, population = (
                    False,
                    POP_OWN_WRONG_FOLDER,
                )  # pessimistic: an unknown own keyword counts as absent
        else:
            label = label_concept(words, item)
            if label is None and kind == KIND_OWN and own_folder and own_wrong_folder(words, item):
                label, population = False, POP_OWN_WRONG_FOLDER
        scoped = None if user is None else user.get(c["source_id"])
        hit = (
            None
            if scoped is None
            else scoped.lookup(c["content_id"], [keyword] if keyword is not None else words)
        )
        excluded = (
            None
            if exclusions is None or kind != KIND_KEYWORD or keyword is None
            else exclusions.match(c["source_id"], c["content_id"], kind, [keyword])
        )
        if excluded is not None and hit is not None and exclusions is not None:
            exclusions.mark(excluded, REASON_USER_WINS)  # the user's sight outranks the agents
            excluded = None
        if scoped is not None and hit is not None:
            prior = (
                PRIOR_GOLD
                if label is True
                else PRIOR_WRONG_FOLDER
                if population == POP_OWN_WRONG_FOLDER
                else PRIOR_CONSTRUCTION
                if label is False
                else PRIOR_UNKNOWN
            )
            if hit.value is None:
                counts["user_verdict_unsure"] += 1
                continue
            if scoped.note(
                counts, hit, hit.value, prior, c["content_id"], [keyword] if keyword is not None else words
            ):
                label, population = hit.value, POP_USER_VERDICT
        if label is None:
            counts["unknown_or_partial"] += 1
            continue
        if not label and population == POP_GOLD and not item.production:
            population = POP_CONSTRUCTION
        if excluded is not None and exclusions is not None:
            if item.split == TEST:
                exclusions.mark(excluded, REASON_TEST)
                counts["vlm_label_exclusion_test_kept"] += 1
            else:
                exclusions.mark(excluded, USED)
                counts["excluded_ground_truth_error"] += 1
                counts[f"excluded_ground_truth_error_{population}"] += 1
                continue
        counts[f"{kind}_{'present' if label else 'absent'}_{population}"] += 1
        key = calibration_key_of(role, c["scoring_mode"], c["provider"], c["model_id"], kind_groups[kind])
        out.append(
            VlmRow(
                c["source_id"],
                c["content_id"],
                item.split,
                role_name,
                kind,
                key,
                float(c["raw_p_present"]),
                label,
                population,
                str(c["relative_path"]),
                tuple(words),
                keyword,
                ask_key,
            )
        )
    counts["rows"] = len(out)
    return out, dict(counts)


def modes_of_answers(
    roles: Mapping[str, RoleIdentity], rows: Sequence[VlmRow]
) -> tuple[dict[str, RoleIdentity], dict[str, dict[str, str]]]:
    """The scoring mode of each role as the STORED answers have it (T-VLMKINDS). A role configured `score_first_token` on a
    backend without logprobs is answered in `structured_answer` (the client's fallback), so the rows carry the mode the
    answer was scored in and the calibration key follows it; the profile's mode is not the truth about an answer. A role
    whose rows include its configured mode keeps it (nothing changes); one whose rows all hold one other mode follows
    them and says so (returned notes); several modes and none the configured one is refused (no mode is guessed, and a
    calibration is never fitted across modes)."""
    out = dict(roles)
    notes: dict[str, dict[str, str]] = {}
    for name, role in roles.items():
        modes = sorted({r.key[0] for r in rows if r.role == name})
        if not modes or role.mode in modes:
            continue
        if len(modes) > 1:
            raise FitInputError(
                f"stage S7 (vlm_calls): the answers of role {name!r} were scored in {len(modes)} modes ({', '.join(modes)}) "
                f"and none is the configured mode {role.mode!r}; a calibration is never fitted across modes, so no mode "
                "is chosen here: collect again in one mode, or set the role's mode to the one that should be fitted"
            )
        out[name] = dataclasses.replace(role, mode=modes[0])
        notes[name] = {"configured": role.mode, "stored": modes[0]}
    return out, notes


def merge_runs(
    runs: Sequence[tuple[str, Sequence[VlmRow]]],
) -> tuple[list[VlmRow], dict[str, Any]]:
    """The labelled rows of several collection runs, one list: a row that two runs hold (the same ask_key AND request kind,
    `VlmRow.identity`) counts once; the same ask_key under another kind is another row (kept, and counted per run as
    `kept_as_another_kind`), because the kinds are fitted apart and one stored answer is a sample of each kind it was asked
    as. Rows with different ask_keys stay separate even when their image and keywords agree (their prompts differ, so they
    are two paid answers). One ask_key with two different labels, splits or raw answers is refused, whatever the kind (a
    stored answer is one value, and a copy of an image inherits its original's split; two values would mean the runs
    disagree about the gold, and no row is guessed). A repeat within a kind keeps the row of the earlier run (the order of
    `fit.vlm_runs`); when its population differs it is counted (`population_differs` per run, `population_differs_pairs`
    overall, both populations named), not refused. Returns the rows and a count per run."""
    seen: dict[tuple[str, str], tuple[str, VlmRow]] = {}  # (ask_key, kind) -> first run and row
    by_ask: dict[str, tuple[str, VlmRow]] = {}  # ask_key -> first run and row, whatever the kind
    out: list[VlmRow] = []
    per_run: dict[str, dict[str, int]] = {}
    population_pairs: dict[
        str, int
    ] = {}  # "<kept population>|<dropped population>" -> repeats within one kind
    for run_id, rows in runs:
        stats = per_run.setdefault(
            run_id,
            {
                "rows": 0,
                "kept": 0,
                "kept_as_another_kind": 0,
                "duplicate_of_an_earlier_run": 0,
                "population_differs": 0,
            },
        )
        for r in rows:
            stats["rows"] += 1
            if not r.ask_key:
                raise FitInputError(
                    f"collection run {run_id!r}: a {r.kind} row ({r.relative_path}) has no ask_key, so it cannot be told "
                    "from another question"
                )
            # one answer is one value: label, split and raw agree for every row of an ask_key, in whatever kind it was
            # asked. The population (gold, construction, own_wrong_folder) is NOT compared here: it follows the kind (an
            # own-folder request can be `own_wrong_folder` where the same answer asked as a candidate is `construction`),
            # so it can differ across kinds with the label unchanged. Within one kind it can still differ between two
            # scenarios that judge the same content with different gold (T-VLMFITP3): the row of the earlier entry of
            # `fit.vlm_runs` is kept and the difference is counted, never refused (the population feeds the report counts,
            # not the fitted map)
            first_of_ask = by_ask.get(r.ask_key)
            if first_of_ask is not None:
                _same_answer(first_of_ask, (run_id, r))
            else:
                by_ask[r.ask_key] = (run_id, r)
            if r.identity() in seen:
                stats["duplicate_of_an_earlier_run"] += 1
                kept_population = seen[r.identity()][1].population
                if kept_population != r.population:
                    stats["population_differs"] += 1
                    pair = f"{kept_population}|{r.population}"
                    population_pairs[pair] = population_pairs.get(pair, 0) + 1
                continue
            seen[r.identity()] = (run_id, r)
            out.append(r)
            stats["kept"] += 1
            if first_of_ask is not None:
                stats["kept_as_another_kind"] += 1
    return out, {"runs": per_run, "population_differs_pairs": dict(sorted(population_pairs.items()))}


def _same_answer(first: tuple[str, VlmRow], now: tuple[str, VlmRow]) -> None:
    (other_run, other), (run_id, r) = first, now
    if other.label != r.label or other.split != r.split or other.raw != r.raw:
        raise FitInputError(
            f"collection runs {other_run!r} and {run_id!r} hold the same question ({other.kind} and {r.kind}, "
            f"{r.relative_path}) with different answers, labels or splits (raw {other.raw} vs {r.raw}, label "
            f"{other.label} vs {r.label}, split {other.split} vs {r.split}): the runs do not describe one collection"
        )
