"""Unit and property tests: the seeded generator, the keyword parser and the dev/test split."""

from __future__ import annotations

import collections
import hashlib
import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.ground_truth.config import FolderModeSettings
from curation.ground_truth.keywords import Compare, read_concept_text, render_concept_text, split_keywords
from curation.ground_truth.rng import NameSource, Stream, derive_seed
from curation.ground_truth.split import DEV, TEST, FolderUnit, assign_split, components_of

NFC_FOLD = Compare("NFC", True)


# ---- generator -----------------------------------------------------------------------------------------------
def test_gt_rng_pinned_vectors() -> None:
    """Values computed from the definition (SHA-256 of length-prefixed parts and an 8-byte counter): they must not
    change with the platform, the Python version or this code base."""
    s = Stream(1, "a")
    assert [s.u64() for _ in range(3)] == [13058546897694415393, 1851906958374398990, 15715802397308239879]
    first = hashlib.sha256(
        (1).to_bytes(8, "big") + b"1" + (1).to_bytes(8, "big") + b"a" + (0).to_bytes(8, "big")
    ).digest()
    assert int.from_bytes(first[:8], "big") == 13058546897694415393
    assert Stream(5, "x", "y").shuffled(list(range(8))) == [2, 1, 7, 0, 3, 6, 4, 5]
    assert derive_seed(0, "wrong_folder", "0") == 6120573017537668194


def test_gt_rng_streams_are_independent_and_repeatable() -> None:
    assert Stream(3, "a").u64() == Stream(3, "a").u64()
    assert Stream(3, "a").u64() != Stream(3, "b").u64() != Stream(4, "a").u64()
    parent = Stream(3, "p")
    parent.u64()
    assert parent.child("c").u64() == Stream(3, "p").child("c").u64(), (
        "a child does not depend on the parent's position"
    )
    assert Stream(3, "ab").u64() != Stream(3, "a", "b").u64(), "labels are length-prefixed"


def test_gt_rng_below_is_unbiased_enough() -> None:
    counts = collections.Counter(
        Stream(9, "u").below(3) for _ in range(1)
    )  # one draw per fresh stream is not a test
    s = Stream(9, "u")
    counts = collections.Counter(s.below(3) for _ in range(3000))
    assert set(counts) == {0, 1, 2} and all(850 < c < 1150 for c in counts.values())
    with pytest.raises(ValueError):
        s.below(0)


@given(st.integers(0, 2**40), st.lists(st.integers(), max_size=30))
def test_gt_rng_shuffle_is_a_permutation(seed: int, items: list[int]) -> None:
    out = Stream(seed, "p").shuffled(items)
    assert sorted(out) == sorted(items) and out == Stream(seed, "p").shuffled(items)


@given(st.integers(0, 2**40), st.integers(1, 200))
def test_gt_rng_below_in_range(seed: int, n: int) -> None:
    s = Stream(seed, "r")
    assert all(0 <= s.below(n) < n for _ in range(20))


def test_gt_names_are_unique_and_fixed_width() -> None:
    names = NameSource(Stream(1, "n"), 3)  # 4096 possible values: forces the uniqueness loop to work
    got = [names.next() for _ in range(2000)]
    assert len(set(got)) == 2000 and all(len(n) == 3 for n in got)


# ---- keyword parser ---------------------------------------------------------------------------------------------
def test_gt_keywords_split_trim_drop_dedupe() -> None:
    out = split_keywords(" hoa sen | Lotus ||  LOTUS|temple ", "|", NFC_FOLD)
    assert out.keywords == ("hoa sen", "Lotus", "temple")
    assert out.problems == ("empty_piece", "duplicate_piece:LOTUS")


def test_gt_keywords_accents_distinguish_and_nfc_unifies() -> None:
    decomposed = unicodedata.normalize("NFD", "chùa")
    out = split_keywords(f"chùa|{decomposed}|chua|CHÙA", "|", NFC_FOLD)
    assert out.keywords == ("chùa", "chua"), (
        "NFC and case folding unify the forms; the unaccented keyword stays"
    )
    nfd = split_keywords(f"chùa|{decomposed}", "|", Compare("NFD", True))
    assert nfd.keywords == ("chùa",)
    no_fold = split_keywords("Lotus|lotus", "|", Compare("NFC", False))
    assert no_fold.keywords == ("Lotus", "lotus")


def test_gt_keywords_other_separator_and_scripts() -> None:
    assert split_keywords("猫；犬;Кот", ";", NFC_FOLD).keywords == ("猫；犬", "Кот"), (
        "only the configured separator splits"
    )


@given(
    st.lists(
        st.text(
            alphabet=st.characters(
                blacklist_characters="|", blacklist_categories=["Cs"]
            ),  # no lone surrogates
            max_size=6,
        ),
        max_size=8,
    )
)
def test_gt_keywords_properties(pieces: list[str]) -> None:
    out = split_keywords("|".join(pieces), "|", NFC_FOLD)
    folds = [NFC_FOLD.fold(k) for k in out.keywords]
    assert len(set(folds)) == len(folds), "no two keywords are equal after folding"
    assert all(k == k.strip() and k for k in out.keywords)
    assert split_keywords("|".join(out.keywords), "|", NFC_FOLD).keywords == out.keywords, (
        "parsing is idempotent"
    )
    # the first occurrence of each folded keyword wins, in order
    expected: list[str] = []
    for p in pieces:
        t = p.strip()
        if t and NFC_FOLD.fold(t) not in {NFC_FOLD.fold(e) for e in expected}:
            expected.append(t)
    assert list(out.keywords) == expected


def test_gt_concept_text_roundtrip_keeps_description_and_line_ending() -> None:
    raw = "﻿hoa sen|Lotus\r\nMô tả\r\nhai dòng".encode()
    text = read_concept_text(raw, "utf-8")
    assert (text.first_line, text.description, text.has_bom, text.eol) == (
        "hoa sen|Lotus",
        "Mô tả\r\nhai dòng",
        True,
        "\r\n",
    )
    assert render_concept_text("Lotus", text, "utf-8") == "﻿Lotus\r\nMô tả\r\nhai dòng".encode()
    assert read_concept_text(b"kw", "utf-8").eol == ""


def test_gt_folder_mode_values_are_validated() -> None:
    from gt_helpers import folder_mode_values

    from curation.ground_truth import GroundTruthConfigError

    assert FolderModeSettings.from_values(folder_mode_values()).separator == "|"
    bad = folder_mode_values() | {"keyword_separator": ""}
    with pytest.raises(GroundTruthConfigError, match="keyword_separator"):
        FolderModeSettings.from_values(bad)


# ---- split ------------------------------------------------------------------------------------------------------
def units(spec: dict[str, tuple[set[str], int]]) -> list[FolderUnit]:
    return [FolderUnit(n, frozenset(k), c) for n, (k, c) in sorted(spec.items())]


unit_specs = st.dictionaries(
    st.text(alphabet="abcdefghij", min_size=1, max_size=3),
    st.tuples(st.sets(st.sampled_from("klmnopqr"), min_size=1, max_size=3), st.integers(1, 6)),
    min_size=2,
    max_size=10,
)


@given(unit_specs, st.integers(0, 1000), st.floats(0.1, 0.9))
def test_gt_split_components_never_straddle(
    spec: dict[str, tuple[set[str], int]], seed: int, frac: float
) -> None:
    us = units(spec)
    res = assign_split(us, "keyword_components", frac, Stream(seed, "split"))
    for a in us:
        for b in us:
            if a.folds & b.folds:
                assert res.side[a.name] == res.side[b.name], "folders that share a keyword stay on one side"
                assert res.group[a.name] == res.group[b.name]
    assert set(res.side) == {u.name for u in us} and set(res.side.values()) <= {DEV, TEST}
    if len(res.components) >= 2:
        assert set(res.side.values()) == {DEV, TEST}, "both sides get a unit"
    assert res.side == assign_split(us, "keyword_components", frac, Stream(seed, "split")).side


@given(unit_specs)
def test_gt_split_components_match_a_brute_force_closure(spec: dict[str, tuple[set[str], int]]) -> None:
    us = units(spec)
    got = {frozenset(c) for c in components_of(us)}
    comps = [{u.name} for u in us]
    changed = True
    while changed:  # transitive closure by repeated merging: the oracle the union-find must equal
        changed = False
        for i in range(len(comps)):
            for j in range(i + 1, len(comps)):
                fi = set().union(*(next(u.folds for u in us if u.name == n) for n in comps[i]))
                fj = set().union(*(next(u.folds for u in us if u.name == n) for n in comps[j]))
                if fi & fj:
                    comps[i] |= comps.pop(j)
                    changed = True
                    break
            if changed:
                break
    assert got == {frozenset(c) for c in comps}


def test_gt_split_per_folder_can_separate_a_shared_keyword() -> None:
    us = units({f"f{i}": ({"k"}, 3) for i in range(12)})  # every folder shares one keyword
    kc = assign_split(us, "keyword_components", 0.5, Stream(1, "s"))
    pf = assign_split(us, "per_folder", 0.5, Stream(1, "s"))
    assert len(set(kc.side.values())) == 1 or len(kc.components) == 1
    assert set(pf.side.values()) == {DEV, TEST}, "per_folder assigns each folder alone"


def test_gt_split_dev_fraction_is_approached_by_image_count() -> None:
    us = units({f"f{i:02d}": ({f"k{i}"}, 5) for i in range(20)})
    for frac in (0.25, 0.5, 0.8):
        res = assign_split(us, "per_folder", frac, Stream(2, "s"))
        share = res.image_share(us)
        assert abs(share[DEV] / 100 - frac) <= 0.05
