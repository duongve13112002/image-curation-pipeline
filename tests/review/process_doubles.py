"""TEST DOUBLES of the ownership scope of one agent CLI call (T-013c). They stand in for `process.open_container()` so a test
can make teardown fail or the scope refuse a child without a real platform failure; the scope they wrap is a real one."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from curation.review.process import Child, Container, ContainmentError


class Stubborn:
    """A scope whose kill takes no effect and whose close keeps the processes alive: a failed teardown."""

    def __init__(self, inner: Container) -> None:
        self.inner = inner

    def spawn(self, argv: Sequence[str], **streams: Any) -> Child:
        return self.inner.spawn(argv, **streams)

    def alive(self) -> bool:
        return self.inner.alive()

    def kill(self) -> None:
        return None

    def close(self) -> None:
        return None


class Recording:
    """A real scope that remembers the PID of every child it created (so a test can look at a child the call never returned)."""

    def __init__(self, inner: Container, pids: list[int]) -> None:
        self.inner, self.pids = inner, pids

    def spawn(self, argv: Sequence[str], **streams: Any) -> Child:
        child = self.inner.spawn(argv, **streams)
        self.pids.append(child.pid)
        return child

    def alive(self) -> bool:
        return self.inner.alive()

    def kill(self) -> None:
        self.inner.kill()

    def close(self) -> None:
        self.inner.close()


class Refusing:
    """A scope that cannot take the child (the job refuses the creation): nothing is created."""

    def __init__(self, seen: list[Sequence[str]]) -> None:
        self.seen = seen

    def spawn(self, argv: Sequence[str], **streams: Any) -> Child:
        self.seen.append(list(argv))
        raise ContainmentError("refused on purpose")

    def alive(self) -> bool:
        return False

    def kill(self) -> None:
        return None

    def close(self) -> None:
        return None
