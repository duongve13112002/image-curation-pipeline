"""TEST DOUBLES of the ownership scope of one agent CLI call (T-013c). They stand in for `process.open_container()` so a test
can make teardown fail or the scope refuse a child without a real platform failure; the scope they wrap is a real one."""

from __future__ import annotations

import subprocess

from curation.review.process import Container, ContainmentError


class Stubborn:
    """A scope whose kill takes no effect and whose close keeps the processes alive: a failed teardown."""

    def __init__(self, inner: Container) -> None:
        self.inner = inner
        self.creationflags = inner.creationflags
        self.new_session = inner.new_session

    def adopt(self, proc: subprocess.Popen[bytes]) -> None:
        self.inner.adopt(proc)

    def alive(self) -> bool:
        return self.inner.alive()

    def kill(self) -> None:
        return None

    def close(self) -> None:
        return None


class Refusing:
    """A scope that cannot take the child (the job refuses the assignment)."""

    def __init__(self, inner: Container, seen: list[int]) -> None:
        self.inner, self.seen = inner, seen
        self.creationflags = inner.creationflags
        self.new_session = inner.new_session

    def adopt(self, proc: subprocess.Popen[bytes]) -> None:
        self.seen.append(proc.pid)
        raise ContainmentError("refused on purpose")

    def alive(self) -> bool:
        return self.inner.alive()

    def kill(self) -> None:
        self.inner.kill()

    def close(self) -> None:
        self.inner.close()
