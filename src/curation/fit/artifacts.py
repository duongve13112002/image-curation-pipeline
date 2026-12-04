"""Writing the fitted artifacts (T-022b): `router_calibrator.v0` and `vlm_calibration.v0` files directly under the data root,
and the collection file of the VLM collection run.

A fit result carries each document without its run identity and hash (`FitResult.artifacts`): the document survives a
resume, the identity (`fit_id`, `evidence_report`) is the CURRENT run's and is filled here, then the hash is computed over
the canonical body (`router/artifact.py`). Every file is checked by the reader that will load it (`parse_calibrator`,
`parse_calibration`) before it is written and read back through the reader's own loader afterwards. The previous bytes of
each file are kept, so a run that fails after the write puts them back (`Written.undo`): an artifact must never outlive the
report and the overlay that cite it.

Two SHA-256 forms name one artifact file (T-E2ESRC, defect 6: a difference between them is no defect). The ARTIFACT hash is
the one this module writes into the file's own `sha256` member and into the record (`info.calibrator_artifacts`), and the
one every fit message and the overlay's release text print: it covers the canonical body (the document without its
`sha256` member, keys sorted, compact separators, UTF-8; `router/artifact.py` `body_sha256`), so it survives a re-save with
other whitespace. The FILE hash is `sha256sum` of the bytes on disk (copy ledgers and run records print it); it differs
from the artifact hash by construction, and a byte-identical copy keeps both. Compare like with like: the artifact hash
of a file is the value of its `sha256` member.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, cast

from curation.profile.enums import CALIBRATOR_ARTIFACTS as _CALIBRATOR_ARTIFACTS
from curation.router.artifact import body_sha256, canonical
from curation.router.calibrator import (
    REFERENCE_SCHEMA_ID,
    load_calibrator,
    load_reference_calibrator,
    parse_calibrator,
    parse_reference_calibrator,
)
from curation.router.calibrator import SCHEMA_ID as ROUTER_SCHEMA
from curation.router.settings import RouterSettings
from curation.storage import ObjectNotFound, Storage
from curation.storage.base import write_bytes
from curation.storage.keys import same_key
from curation.vlm.stage_calibration import (
    COLLECT_FIT_ID,
    IMAGE_SOURCE_ORIGINAL,
    KEY_FIELDS,
    USE_ADJUDICATE,
    VLM_DIGEST_KEY,
    VLM_USE_KEY,
    load_calibration,
    parse_calibration,
)
from curation.vlm.stage_calibration import SCHEMA_ID as VLM_SCHEMA

from .cal_settings import CalSettings
from .errors import FitError
from .owned import VLM_ARTIFACT_KEY
from .result import FitResult


@dataclass(frozen=True)
class _Shape:
    """The three members of `RouterSettings` the artifact reader looks at (`router/calibrator.py` `parse_calibrator`):
    the profile's other router values are still sentinels while the fit runs, so the reader is given only these."""

    kind: str
    features: tuple[str, ...]
    keyword_features: tuple[str, ...]
    artifact: str


@dataclass(frozen=True)
class _RefBlock:
    """The two members of `ReferenceSettings` the reference reader looks at (the cuts are still sentinels in the fit)."""

    features: tuple[str, ...]
    artifact: str


@dataclass(frozen=True)
class _RefShape:
    """The members of `RouterSettings` `parse_reference_calibrator` reads."""

    kind: str
    reference_ann: bool
    reference: _RefBlock


# protocol-bound: the record's `info` field (`profile/enums.py`, F3 reads it)
CALIBRATOR_ARTIFACTS = _CALIBRATOR_ARTIFACTS


@dataclass
class Written:
    names: list[str]
    _undo: list[Callable[[], None]]
    sha256: dict[str, str] = field(
        default_factory=dict
    )  # artifact name -> the hash of the file written (T-CANDEXT F6)

    def undo(self, primary: BaseException | None = None) -> None:
        errors: list[BaseException] = []
        for step in reversed(self._undo):
            try:
                step()
            except BaseException as exc:
                if primary is not None:
                    primary.add_note(f"artifact undo failed: {type(exc).__name__}: {exc}")
                else:
                    errors.append(exc)
        self._undo.clear()
        if errors:
            raise errors[0]


def finalize(doc: dict[str, Any], run_id: str, evidence_report: str) -> dict[str, Any]:
    """The document with the current run's identity and its body hash."""
    out = json.loads(json.dumps(doc))
    out["identity"]["fit_id"] = run_id
    out["identity"]["evidence_report"] = evidence_report
    out["sha256"] = body_sha256(out)
    return cast(dict[str, Any], out)


def _previous(store: Storage, name: str) -> bytes | None:
    try:
        return store.backend.read(name)
    except ObjectNotFound:
        return None


def _put(store: Storage, name: str, data: bytes) -> Callable[[], None]:
    old = _previous(store, name)
    write_bytes(store.backend, name, data)

    def undo() -> None:
        if old is None:
            store.backend.delete(name)
        else:
            write_bytes(store.backend, name, old)

    return undo


def write_artifacts(
    store: Storage, results: Sequence[FitResult], s: CalSettings, run_id: str, evidence_report: str
) -> Written:
    """Write the artifact of every adopted result; verified by the real reader before and after the write."""
    check_names(results, s)
    written = Written([], [])
    try:
        for r in results:
            if not r.adopted:
                continue
            for name, doc in r.artifacts.items():
                final = finalize(dict(doc), run_id, evidence_report)
                data = canonical(final)
                if final["schema"] == ROUTER_SCHEMA:
                    shape = cast(
                        RouterSettings,
                        _Shape(final["kind"], s.features, s.keyword_features, name),
                    )
                    model = final["identity"]["embedding_model_id"]
                    parse_calibrator(final, shape, model_id=model)
                    written._undo.append(_put(store, name, data))
                    load_calibrator(store, shape, model_id=model)
                elif final["schema"] == REFERENCE_SCHEMA_ID:
                    # decision 292: the reference head, read back by the reader S6 uses
                    if s.reference_features is None or name != s.reference_artifact:
                        raise FitError(
                            f"artifact {name!r} is a reference calibrator but router.reference does not name it"
                        )
                    ref_shape = cast(
                        RouterSettings,
                        _RefShape(
                            final["kind"],
                            bool(s.reference_ann),
                            _RefBlock(s.reference_features, name),
                        ),
                    )
                    model = final["identity"]["embedding_model_id"]
                    parse_reference_calibrator(final, ref_shape, model_id=model)
                    written._undo.append(_put(store, name, data))
                    load_reference_calibrator(store, ref_shape, model_id=model)
                elif final["schema"] == VLM_SCHEMA:
                    parse_calibration(final)
                    written._undo.append(_put(store, name, data))
                    load_calibration(store, name)
                else:
                    raise FitError(f"artifact {name!r} has the unknown schema {final['schema']!r}")
                written.names.append(name)
                written.sha256[name] = final["sha256"]
    except BaseException:
        written.undo()
        raise
    return written


def check_names(results: Sequence[FitResult], s: CalSettings) -> None:
    """T-VLMCAL F6: before anything is written, refuse two adopted artifacts of one name (the second write would replace
    the first, verified, file) and an artifact named like the collection file the profile's S7 reads."""
    # fix round 1 (F5): names are compared up to case (`same_key`: one file on Windows and macOS)
    seen: dict[str, tuple[str, str]] = {}
    for r in results:
        if not r.adopted:
            continue
        for name in r.artifacts:
            if name.casefold() in seen:
                other, owner = seen[name.casefold()]
                raise FitError(
                    f"artifact name {name!r} is written by both `{owner}` (as {other!r}) and `{r.name}` (names equal up to "
                    "case are one file): one file holds one artifact; name the files apart (router.calibrator.artifact, "
                    "router.reference.artifact, fit.vlm_artifact)"
                )
            if same_key(name, s.vlm_collection_artifact):
                raise FitError(
                    f"artifact {name!r} of `{r.name}` names the profile's vlm.stage.calibration_artifact "
                    f"{s.vlm_collection_artifact!r} (the collection file S7 reads; equal up to case): the fit never "
                    "overwrites it; "
                    "name another file"
                )
            seen[name.casefold()] = (name, r.name)


def bind_artifact_values(results: Sequence[FitResult], planned: Mapping[str, str]) -> list[FitResult]:
    """T-VLMCAL (decision 513, F2/F3): an adopted VLM calibration file is adopted with its digest and the `adjudicate`
    use, so the overlay activates the three together; the digest is the canonical-body hash `write_artifacts` gives the
    file (`planned_artifact_hashes`), never typed. Pure; other results pass unchanged."""
    out: list[FitResult] = []
    for r in results:
        name = r.values.get(VLM_ARTIFACT_KEY) if r.adopted else None
        if isinstance(name, str) and name in planned:
            r = replace(r, values={**r.values, VLM_DIGEST_KEY: planned[name], VLM_USE_KEY: USE_ADJUDICATE})
        out.append(r)
    return out


def planned_artifact_hashes(
    results: Sequence[FitResult], run_id: str, evidence_report: str
) -> dict[str, str]:
    """{artifact name: the SHA-256 `write_artifacts` will give it} for every adopted result, known before anything is written
    so the overlay merge can tell a replaced calibrator (T-CANDEXT fix round 2, RR1). The hash covers the run identity, so a
    refit under another run id always differs; the same run id over the same fit gives the same hash."""
    return {
        name: str(finalize(dict(doc), run_id, evidence_report)["sha256"])
        for r in results
        if r.adopted
        for name, doc in r.artifacts.items()
    }


def info_with_hashes(info: Mapping[str, Any], written: Written | None) -> Mapping[str, Any]:
    """The record's `info` plus the hash of every artifact this run wrote, so `combine` can tell a gold run id reused after a
    refit (T-CANDEXT F6); the info is returned as it is when nothing was written."""
    if written is None or not written.sha256:
        return info
    return {**info, CALIBRATOR_ARTIFACTS: dict(written.sha256)}


def collect_document(keys: Sequence[tuple[Any, ...]]) -> dict[str, Any]:
    """The identity map of a collection run: one isotonic entry (x = y = [0, 1]) per distinct key. S7 never turns it into a
    probability (`Calibration.collect`): the rows keep the raw answer and stay unadjudicated."""
    seen: list[tuple[Any, ...]] = []
    for key in keys:
        if key not in seen:
            seen.append(key)
    if not seen:
        raise FitError("a collection file needs at least one calibration key")
    for key in seen:
        if key[KEY_FIELDS.index("image_source")] != IMAGE_SOURCE_ORIGINAL:
            raise FitError(f"unexpected image source in the calibration key {key!r}")
    doc: dict[str, Any] = {
        "schema": VLM_SCHEMA,
        "identity": {"fit_id": COLLECT_FIT_ID, "evidence_report": "none: identity map of a collection run"},
        "entries": [
            {"key": dict(zip(KEY_FIELDS, key, strict=True)), "method": "isotonic", "x": [0, 1], "y": [0, 1]}
            for key in seen
        ],
    }
    doc["sha256"] = body_sha256(doc)
    return doc
