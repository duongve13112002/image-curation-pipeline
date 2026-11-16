"""Natural file-name order (`curation.naturalorder`, decision 274): Hypothesis properties under the derandomized `ci`
profile (tests/concepts/conftest.py) plus the examples the documents name."""

from __future__ import annotations

import unicodedata

from hypothesis import given
from hypothesis import strategies as st

from curation.naturalorder import natural_key

NAMES = st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=12) | st.from_regex(
    r"[a-zA-Z_]{0,3}[0-9]{0,6}[a-z.]{0,4}", fullmatch=True
)


def test_documented_examples() -> None:
    names = ["img10.png", "img2.png", "img1.png", "IMG3.png", "img01.png", "a", "10", "9"]
    assert sorted(names, key=natural_key) == [
        "9",
        "10",
        "a",
        "img1.png",
        "img01.png",
        "img2.png",
        "IMG3.png",
        "img10.png",
    ]


@given(NAMES, NAMES)
def test_the_order_is_total_and_antisymmetric(a: str, b: str) -> None:
    ka, kb = natural_key(a), natural_key(b)
    assert (ka == kb) == (a == b)  # different names never tie
    assert (ka < kb) + (kb < ka) + (ka == kb) == 1


@given(NAMES, NAMES, NAMES)
def test_the_order_is_transitive(a: str, b: str, c: str) -> None:
    x, y, z = sorted((a, b, c), key=natural_key)
    assert natural_key(x) <= natural_key(y) <= natural_key(z)


@given(NAMES)
def test_the_key_does_not_depend_on_the_platform_spelling_of_the_name(name: str) -> None:
    """Same text in NFC or NFD (macOS and some Linux copies write NFD) sorts at the same place among other names; only
    the final byte tie breaker differs."""
    nfd = unicodedata.normalize("NFD", name)
    assert natural_key(nfd)[0] == natural_key(unicodedata.normalize("NFC", name))[0]


@given(st.integers(min_value=0, max_value=10**30), st.integers(min_value=0, max_value=10**30))
def test_digit_runs_compare_by_value(m: int, n: int) -> None:
    assert (natural_key(f"x{m}") < natural_key(f"x{n}")) == (m < n)


def test_names_equal_after_case_folding_or_normalisation_still_differ() -> None:
    """The byte tie breaker keeps the order total: `a.png` and `A.png` (both on Linux), NFC and NFD spellings."""
    nfc, nfd = "é.png", "é.png"
    assert natural_key("A.png") != natural_key("a.png")
    assert natural_key(nfc) != natural_key(nfd) and natural_key(nfc)[0] == natural_key(nfd)[0]
    assert sorted(["a.png", "A.png"], key=natural_key) == ["A.png", "a.png"]  # UTF-8 bytes: `A` < `a`


def test_very_long_digit_runs_never_raise() -> None:
    long_a, long_b = "1" + "0" * 10_000, "9" * 10_000
    assert natural_key(long_b) < natural_key(long_a)  # 10 000 nines < 1 followed by 10 000 zeros
