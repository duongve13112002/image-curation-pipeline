"""In-process transport double for tests with synthetic thumbnail closures."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, wait
from typing import Any, cast

from curation.review import export


class ReaderPoolDouble:
    def __init__(
        self, store: Any, settings: Any, clock: Any, executor: Callable[..., Any] = ThreadPoolExecutor
    ) -> None:
        self.store = store
        self.clock = clock
        self.pool = executor(settings.workers)

    def __enter__(self) -> ReaderPoolDouble:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.pool.shutdown(wait=True, cancel_futures=True)

    def submit(self, name: str, fn: Callable[..., Any], *args: Any) -> Future[Any]:
        def read() -> Any:
            self.check()
            return fn(self.store, *args)

        return cast(Future[Any], self.pool.submit(read))

    def now(self) -> float:
        return float(cast(Any, export).time.monotonic())

    def check(self) -> None:
        if self.now() >= self.clock.due:
            raise TimeoutError("review export timed out")

    def collect(self, jobs: list[tuple[str, Future[Any]]]) -> list[Any]:
        self.check()
        _, pending = wait([future for _, future in jobs], timeout=max(0.0, self.clock.due - self.now()))
        if pending:
            raise TimeoutError("review export timed out; thumbnail reads unfinished")
        return [future.result(timeout=0) for _, future in jobs]
