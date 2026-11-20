"""LABELLED TEST DOUBLES of the stage run functions for the `curate` tests: each returns the stage's real summary type, runs no
model, reads no image and records its call. They prove the command's composition, never a stage's behaviour."""

from __future__ import annotations

import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from curation.cli.compose import Runners
from curation.concepts.run import ConceptsReport, SourceReport
from curation.decision.run import DecideSummary
from curation.decision.run import ShardResult as DecideShard
from curation.decode.run import PassReport as DecodeReport
from curation.decode.shard import ShardReport
from curation.dedup.run import DedupSummary
from curation.dedup.run import PhaseResult as DedupPhase
from curation.export.run import ExportSummary
from curation.flags.run import PhaseResult as FlagsPhase
from curation.flags.run import S5Summary
from curation.gpu_pass.run import PassReport as GpuReport
from curation.gpu_pass.shard import ShardResult as GpuShard
from curation.review.export import ExportReport
from curation.review.import_ import ImportReport
from curation.router.run import RouterSummary
from curation.router.run import ShardResult as RouterShard
from curation.vlm.stage import ChunkResult, StageSummary

NOT_FITTED = "thresholds unfitted"  # the reason the stage itself gives (docs/stages/S4-dedup.md)


@dataclass
class Calls:
    """Calls in order: (stage name, args, kwargs). `resumed` makes every double report its work as already committed."""

    log: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = field(default_factory=list)
    resumed: bool = False
    raises: dict[str, BaseException] = field(
        default_factory=dict
    )  # a `KeyboardInterrupt` models Ctrl-C (T-FUP3)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def hit(self, name: str, args: tuple[Any, ...], kwargs: dict[str, Any]) -> None:
        with self.lock:
            self.log.append((name, args, kwargs))
        if name in self.raises:
            raise self.raises[name]

    def names(self) -> list[str]:
        return [n for n, _, _ in self.log]

    def args_of(self, name: str) -> tuple[Any, ...]:
        return next(a for n, a, _ in self.log if n == name)


def make_runners(calls: Calls, **override: Callable[..., Any]) -> Runners:
    def decode(*a: Any, **k: Any) -> DecodeReport:
        calls.hit("decode", a, k)
        return DecodeReport(
            "h",
            shards=[
                ShardReport("s0", "crawl", 3, skipped=calls.resumed),
                ShardReport("s1", "crawl", 1, skipped=calls.resumed),
            ],
        )

    def gpu_pass(*a: Any, **k: Any) -> GpuReport:
        calls.hit("gpu_pass", a, k)
        r = GpuReport("h")
        if calls.resumed:
            r.already_done.extend(["s0", "s1"])
        else:
            r.shards.extend([GpuShard("s0", "crawl", 0), GpuShard("s1", "crawl", 1)])
        return r

    def concepts(*a: Any, **k: Any) -> ConceptsReport:
        calls.hit("concepts", a, k)
        rep = SourceReport("crawl")
        (rep.done_before if calls.resumed else rep.ran).extend(["text", "concepts", "stats", "scores"])
        return ConceptsReport(sources={"crawl": rep})

    def dedup(*a: Any, **k: Any) -> DedupSummary:
        calls.hit("dedup", a, k)
        status = "resumed" if calls.resumed else "done"
        return DedupSummary(
            [
                DedupPhase("center", status, counts={"nodes": 4}),
                DedupPhase("pairs", status),
                DedupPhase("clusters", "not_run", NOT_FITTED),
            ]
        )

    def flags(*a: Any, **k: Any) -> S5Summary:
        calls.hit("flags", a, k)
        status = "resumed" if calls.resumed else "done"
        return S5Summary(
            [
                FlagsPhase(
                    "flags",
                    status,
                    lines=("blur not_run: fit_from_gt threshold", "nsfw ran (2 flags)"),
                    counts={"not_run": 1, "ran": 1},
                ),
                FlagsPhase(
                    "dedup_rep",
                    "not_run",
                    "the S4 clusters phase has not committed (its thresholds are not fitted)",
                ),
            ]
        )

    def router(*a: Any, **k: Any) -> RouterSummary:
        calls.hit("router", a, k)
        status = "resumed" if calls.resumed else "done"
        return RouterSummary(
            "h", [RouterShard("r0", "crawl", status, {"present": 2, "uncertain": 1})], ["relations_absent"]
        )

    def adjudication(*a: Any, **k: Any) -> StageSummary:
        calls.hit("adjudication", a, k)
        status = "resumed" if calls.resumed else "done"
        return StageSummary("h", [ChunkResult("vlm/0", status, 3)], 3, None, 0, {}, 0 if calls.resumed else 3)

    def decisions(*a: Any, **k: Any) -> DecideSummary:
        calls.hit("decisions", a, k)
        status = "resumed" if calls.resumed else "done"
        return DecideSummary("done", shards=(DecideShard("d0", status),), counts={"outcome:keep": 3})

    def export(*a: Any, **k: Any) -> ExportSummary:
        calls.hit("export", a, k)
        return ExportSummary(
            "resumed" if calls.resumed else "done", latest={"run_id": k.get("run_id"), "attempt_id": "a1"}
        )

    def review_export(*a: Any, **k: Any) -> ExportReport:
        calls.hit("review_export", a, k)
        return ExportReport(
            written=[] if calls.resumed else ["review/r/batch-1.parquet"], items=0 if calls.resumed else 5
        )

    def review_import(*a: Any, **k: Any) -> ImportReport:
        calls.hit("review_import", a, k)
        return ImportReport(
            committed=not calls.resumed,
            files=["review/r/verdicts-1.parquet"],
            n_rows=5,
            n_new=0 if calls.resumed else 5,
        )

    def review_run(*a: Any, **k: Any) -> Any:
        """TEST DOUBLE: T-REVRUN `run_review` (the real runner has its own tests, tests/review)."""
        from curation.review import RunReport

        calls.hit("review_run", a, k)
        return RunReport(answered=[] if calls.resumed else [1], already_answered=[1] if calls.resumed else [])

    def concept_context(*a: Any, **k: Any) -> Any:
        """TEST DOUBLE: T-CTXGEN `concept_context` (the real stage has its own tests, tests/concepts)."""
        from curation.concepts.context import ContextReport, ContextSourceReport

        calls.hit("concept_context", a, k)
        src = ContextSourceReport("main", n_targets=1, n_blocks=1, n_generated=1)
        src.blocks_ran, src.blocks_done_before = (0, 1) if calls.resumed else (1, 0)
        return ContextReport(
            {"main": src}, [{"role": "context_writer", "backend": "main", "backend_defaulted": True}]
        )

    def context_export(*a: Any, **k: Any) -> Any:
        from curation.concepts.context import ExportReport

        calls.hit("context_export", a, k)
        return ExportReport("export", written=[] if calls.resumed else ["main/x/info.txt"])

    base: dict[str, Callable[..., Any]] = {
        "concept_context": concept_context,
        "context_export": context_export,
        "decode": decode,
        "gpu_pass": gpu_pass,
        "concepts": concepts,
        "dedup": dedup,
        "flags": flags,
        "router": router,
        "adjudication": adjudication,
        "decisions": decisions,
        "export": export,
        "review_export": review_export,
        "review_import": review_import,
        "review_run": review_run,
    }
    base.update(override)
    return Runners(**base)


def counter_of(**kw: int) -> Counter[str]:
    return Counter(kw)
