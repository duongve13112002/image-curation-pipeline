"""Seeded, platform-independent randomness for names, selection and the split.

Why not `random`: the standard library guarantees only that `random()` repeats for a seed across Python versions;
`shuffle`, `sample` and `randrange` may change between versions (docs/note/N110). This generator is defined by
SHA-256 (a fixed standard) in counter mode with rejection sampling, so the same seed and labels give the same
sequence on every platform and Python version. It is not for cryptography.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import TypeVar

T = TypeVar("T")
_U64 = 1 << 64


def _pack(parts: Sequence[str]) -> bytes:
    """Length-prefixed concatenation, so ('a', 'bc') and ('ab', 'c') differ."""
    out = bytearray()
    for part in parts:
        raw = part.encode("utf-8", errors="surrogatepass")
        out += len(raw).to_bytes(8, "big") + raw
    return bytes(out)


def digest_hex(*parts: str) -> str:
    """SHA-256 (hex) of length-prefixed parts: a stable identifier for a tuple of texts."""
    return hashlib.sha256(_pack(parts)).hexdigest()


def derive_seed(base: int, *labels: str) -> int:
    """A 63-bit seed derived from the base seed and labels (scenario name, instance index)."""
    digest = hashlib.sha256(_pack((str(base), *labels))).digest()
    return int.from_bytes(digest[:8], "big") & ((1 << 63) - 1)


class Stream:
    """A deterministic stream of 64-bit values for one (seed, labels) pair."""

    def __init__(self, seed: int, *labels: str) -> None:
        self._prefix = _pack((str(seed), *labels))
        self._counter = 0
        self._buf = b""

    def child(self, *labels: str) -> Stream:
        """An independent stream named by extra labels (the parent's position does not matter)."""
        child = Stream(0)
        child._prefix = self._prefix + _pack(labels)
        return child

    def _take(self, n: int) -> bytes:
        while len(self._buf) < n:
            block = hashlib.sha256(self._prefix + self._counter.to_bytes(8, "big")).digest()
            self._counter += 1
            self._buf += block
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def u64(self) -> int:
        return int.from_bytes(self._take(8), "big")

    def below(self, n: int) -> int:
        """A uniform integer in [0, n) by rejection sampling (no modulo bias)."""
        if n <= 0:
            raise ValueError("below() needs a positive bound")
        limit = _U64 - (_U64 % n)
        while True:
            x = self.u64()
            if x < limit:
                return x % n

    def shuffled(self, items: Sequence[T]) -> list[T]:
        """A Fisher-Yates permutation of a copy; the input is not changed."""
        out = list(items)
        for i in range(len(out) - 1, 0, -1):
            j = self.below(i + 1)
            out[i], out[j] = out[j], out[i]
        return out

    def sample(self, items: Sequence[T], k: int) -> list[T]:
        """`k` distinct items in a seeded order (all of them when `k` is at least the length)."""
        return self.shuffled(items)[: max(0, k)]

    def choice(self, items: Sequence[T]) -> T:
        if not items:
            raise ValueError("choice() of an empty sequence")
        return items[self.below(len(items))]

    def token(self, hex_digits: int) -> str:
        """`hex_digits` lowercase hexadecimal digits."""
        return self._take((hex_digits + 1) // 2).hex()[:hex_digits]


class NameSource:
    """Unique opaque names: hexadecimal tokens that carry no information about the file they name."""

    def __init__(self, stream: Stream, hex_digits: int) -> None:
        self._stream, self._digits = stream, hex_digits
        self._used: set[str] = set()

    def next(self) -> str:
        while True:
            token = self._stream.token(self._digits)
            if token not in self._used:
                self._used.add(token)
                return token
