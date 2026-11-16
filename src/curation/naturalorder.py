"""Natural file-name order (decision 274): `img2` before `img10`, the same on Windows and Linux.

The key is a pure function of the name: no locale, no OS call (Windows Explorer's `StrCmpLogicalW` and ICU collation
depend on the locale, so they are not used and their order can differ from this one). The name is NFC-normalised and
cut into maximal runs of ASCII digits and of everything else. A digit run compares by its value, as (number of digits
after stripping leading zeros, the stripped digits), so a run of any length works (`int()` refuses more than
`sys.int_info.default_max_str_digits` digits since Python 3.11); equal values then compare by the run's length (`01`
after `1`). A text run compares case-folded. Runs of different kinds compare digits first. The last tie breaker is the
UTF-8 bytes of the original name, so two different names never compare equal and the order is total."""

from __future__ import annotations

import unicodedata

# protocol-bound: the documented order compares ASCII digit runs only (a script's own digits are text, by design)
_DIGITS = frozenset("0123456789")
_DIGIT_RUN, _TEXT_RUN = 0, 1  # protocol-bound: a digit run sorts before a text run at the same position

Part = tuple[int, int, str, int]
NaturalKey = tuple[tuple[Part, ...], bytes]


def natural_key(name: str) -> NaturalKey:
    """The sort key of `name` (see the module text). Surrogates in a name that was not valid UTF-8 are kept."""
    text = unicodedata.normalize("NFC", name)
    parts: list[Part] = []
    i, n = 0, len(text)
    while i < n:
        j = i
        digit = text[i] in _DIGITS
        while j < n and (text[j] in _DIGITS) == digit:
            j += 1
        run = text[i:j]
        if digit:
            stripped = run.lstrip("0")
            parts.append((_DIGIT_RUN, len(stripped), stripped, len(run)))
        else:
            parts.append((_TEXT_RUN, 0, run.casefold(), 0))
        i = j
    return tuple(parts), name.encode("utf-8", errors="surrogatepass")
