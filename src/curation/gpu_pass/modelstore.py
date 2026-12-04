"""Where the files of a model come from (decision 122, docs/model-storage.md): the parent process asks `ensure_models`
once before it starts a worker, and every worker still verifies size and SHA-256 when it loads.

Order, per model:
1. `models.<id>.path` given: that folder is used as is. Anything missing or wrong there is refused, listed in full;
   nothing is downloaded into or over it.
2. No path: the default folder `<paths.models_dir>/<id>`. All files present: use them (a wrong-size or non-file entry
   is refused, never overwritten; the SHA-256 is checked by the worker that loads the file).
3. Files missing in the default folder: downloaded from the pinned source, each verified before it gets its final
   name, when `model_store.download.enabled`; else refused with the list of files to upload and their records.
All problems of all models are collected first, so one refusal names everything that is wrong."""

from __future__ import annotations

import _thread
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path

from curation.storage.pool import converted_text
from curation.teardown import _is, copy_diagnostic, detached_describe, rank

from .artifacts import FileProblem, inspect_files, resolve_files
from .errors import ArtifactError
from .fetch import FetchResult, fetch_file, read_token, source_url
from .settings import GpuPassSettings, ModelSpec

LOG = logging.getLogger("curation.gpu_pass.modelstore")
GIB = 1024**3


@dataclass(slots=True)
class EnsureReport:
    complete: list[str] = field(default_factory=list)  # model ids whose files were all there
    fetched: list[FetchResult] = field(default_factory=list)

    @property
    def downloaded_bytes(self) -> int:
        return sum(r.bytes_received for r in self.fetched)


def _record(spec: ModelSpec, problem: FileProblem, destination: Path, hub_endpoint: str) -> str:
    entry = problem.entry
    try:
        source = source_url(spec, entry, hub_endpoint)[0]
    except ArtifactError:
        source = f"{spec.repository}@{spec.revision}/{entry.path}"
    return f"{destination} (size {entry.size_bytes}, sha256 {entry.sha256}, source {source})"


def ensure_models(
    project_root: Path,
    settings: GpuPassSettings,
    specs: tuple[ModelSpec, ...],
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    wall: Callable[[], float] = time.time,
) -> EnsureReport:
    cfg = settings.download
    report = EnsureReport()
    refused: list[str] = []
    to_fetch: list[tuple[ModelSpec, FileProblem, Path]] = []
    for spec in specs:
        files = resolve_files(
            project_root, settings.models_dir, spec
        )  # a bad folder or path is a configuration error
        problems = inspect_files(spec, files, deep=False)
        if not problems:
            report.complete.append(spec.model_id)
            continue
        if spec.path is not None:
            refused += [
                f"{p.line()} (models.{spec.model_id}.path is given: the folder is used as is, nothing is downloaded into it)"
                for p in problems
            ]
            continue
        for p in problems:
            if p.kind == "missing":
                to_fetch.append((spec, p, files[p.entry.path]))
            else:
                refused.append(f"{p.line()} (never overwritten: remove the file to download it again)")
    if refused:
        raise ArtifactError("model files refused: " + "; ".join(refused))
    if not to_fetch:
        return report
    if not cfg.enabled:
        listing = "; ".join(_record(s, p, dest, cfg.hub_endpoint) for s, p, dest in to_fetch)
        raise ArtifactError(
            "model files are missing and downloading is off (model_store.download.enabled is false); "
            f"upload these files: {listing}"
        )
    for spec, problem, _ in to_fetch:
        source_url(
            spec, problem.entry, cfg.hub_endpoint
        )  # an unpinned source is refused before any file is asked for
    need = sum(p.entry.size_bytes for _, p, _ in to_fetch)
    if need > cfg.max_total_bytes:
        raise ArtifactError(
            f"the missing model files total {need / GIB:.2f} GiB, more than model_store.download.max_total_gb "
            f"({cfg.max_total_bytes / GIB:g} GiB): nothing was downloaded"
        )
    token = (
        read_token(project_root, cfg.token_key_file)
        if any(spec.source == "huggingface" for spec, _, _ in to_fetch)
        else None
    )

    def one(item: tuple[ModelSpec, FileProblem, Path]) -> FetchResult:
        spec, problem, dest = item
        LOG.info(
            "fetching models.%s file %s (%d bytes)",
            spec.model_id,
            problem.entry.path,
            problem.entry.size_bytes,
        )
        return fetch_file(spec, problem.entry, dest, cfg, token, sleep=sleep, clock=clock, wall=wall)

    # independent files are fetched concurrently; every one is tried, then the first failure is raised
    futures: list[Future[FetchResult]] = [Future() for _ in to_fetch]
    remaining = iter(zip(to_fetch, futures, strict=True))
    claim = threading.Lock()

    def fetch_files() -> None:
        while True:
            with claim:
                pair = next(remaining, None)
            if pair is None:
                return
            item, future = pair
            try:
                future.set_result(one(item))
            except BaseException as exc:
                future.set_exception(exc)

    # A held file may outlive the pass. The stdlib executor's interpreter-exit join would
    # make a normal hard entry wait again after the pass owner has sealed that operation.
    for _ in range(min(cfg.parallel_files, len(to_fetch))):
        _thread.start_new_thread(fetch_files, ())
    failures = [failed for f in futures if (failed := f.exception()) is not None]
    if failures:
        first = rank(failures, what="parallel failure", describe_error=detached_describe)
        # rank from the real type, text through the one total conversion (decision 523)
        if not _is(type(first), Exception) or _is(type(first), ArtifactError):
            raise copy_diagnostic(first)
        raise ArtifactError(converted_text(first))
    report.fetched.extend(f.result() for f in futures)
    return report
