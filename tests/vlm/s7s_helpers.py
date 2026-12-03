"""Helpers of the S7 stage tests (test-only code, never imported by the package).

LABELLED DOUBLES and synthetic tables: the routing tables are built with the stage's own row type, the calibration file is a
hand-made identity map (`vlm_calibration.v2` isotonic from [0, 1] to [0, 1], so the calibrated probability equals the raw
`P_present` and a test sets it through the double server's letter probabilities), the inputs are in memory, and the backend is
the loopback double of `doubles.py`. Nothing here is a fit and no number is a recommendation."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow as pa

from curation.router.artifact import body_sha256
from curation.router.tables import RoutingRow, routing_table
from curation.storage import Storage
from curation.storage.base import write_bytes
from curation.storage.keys import shard_id_for
from curation.vlm.stage import ConceptInfo, request_identity
from curation.vlm.stage_calibration import IMAGE_SOURCE_ORIGINAL, USE_COLLECT, VlmBinding
from curation.vlm.stage_prompts import ConceptText
from curation.vlm.stage_settings import REQUEST_KINDS, ROLE_OF_KIND, StageSettings
from curation.vlm.stage_tables import STAGE
from doubles import Double, Reply, openai_reply
from vlm_helpers import FOUR, dict_config, image_bytes

SRC = "dataset"  # the input source id of the dev example, the one the ready profile has
CAL_NAME = "vlm_calibration.json"
PLACEHOLDER_SHA = "sha256:" + "0" * 64  # test-only: a well-formed digest no file has
# concepts: ordinal -> (folder, keywords, description)
CONCEPTS: dict[int, tuple[str, tuple[str, ...], str | None]] = {
    0: ("cat", ("cat",), "A domestic cat."),
    1: ("dog", ("dog",), None),
    2: ("bird", ("bird",), "Тест: птица"),  # verbatim, any language
    3: ("duo", ("red", "blue"), "Two colours."),
}


def s7s_config(
    root: Path,
    *,
    urls: dict[str, str] | None = None,
    budget: int = 100,
    over: Mapping[str, Any] | None = None,
) -> Any:
    """A `DictConfig` of the ready profile with the stage values set; `over` are dotted overrides applied last."""
    cfg = dict_config(root, urls=urls, budgets={"main": budget})
    cfg.set("vlm.keyword_verification.form", "per_keyword_calls")
    cfg.set("vlm.keyword_verification.p_min", 0.6)
    cfg.set("vlm.max_calls_per_cluster", 3)
    cfg.set("vlm.stage.chunk_requests", 4)
    cfg.set("vlm.stage.calibration_artifact", CAL_NAME)
    # T-VLMCAL: an adjudicating profile; the placeholder digest is replaced by the written double's (`s7s_bind`)
    cfg.set("vlm.stage.calibration_use", "adjudicate")
    cfg.set("vlm.stage.calibration_sha256", PLACEHOLDER_SHA)
    cfg.set("vlm.image_max_side", None)
    cfg.set("input.sources", [{"id": SRC, "root": "in", "mode": "folder", "info_root": None}])
    cfg.values["vlm"]["backends"]["main"]["max_concurrency"] = 4
    for dotted, value in (over or {}).items():
        cfg.set(dotted, value)
    return cfg


def s7s_settings(root: Path, **kw: Any) -> StageSettings:
    """Settings bound to the default identity double of `s7s_calibration_doc` (rebind a custom doc with `s7s_bind`)."""
    s = StageSettings.from_config(s7s_config(root, over=kw), root)
    return s if "vlm.stage.calibration_sha256" in kw else s7s_bind(s, s7s_calibration_doc(s))


def s7s_bind(s: StageSettings, doc: Mapping[str, Any]) -> StageSettings:
    """`s` bound to `doc`'s digest, as the fit overlay binds its own file (T-VLMCAL); a `collect` profile keeps no digest."""
    if s.binding.use == USE_COLLECT:
        return dataclasses.replace(s, binding=VlmBinding(USE_COLLECT, None))
    return dataclasses.replace(s, binding=VlmBinding(s.binding.use, str(doc["sha256"])))


def s7s_calibration_doc(
    settings: StageSettings,
    *,
    modes: tuple[str, ...] = ("score_first_token", "structured_answer"),
    kinds: tuple[str, ...] = REQUEST_KINDS,
) -> dict[str, Any]:
    """An identity calibration DOUBLE for every request kind's group in the given modes (isotonic x = y on [0, 1]);
    `kinds` limits it to some kinds (default all three, one entry per distinct key)."""
    entries = []
    seen: set[str] = set()
    for kind in kinds:
        r = settings.vlm.roles[ROLE_OF_KIND[kind]]
        b = settings.vlm.backends[r.backend]
        for mode in modes:
            key = {
                "scoring_mode": mode,
                "provider": b.provider,
                "model_id": b.model_id,
                "model_revision": b.model_revision,
                "prompt_id": r.prompt_id,
                "image_max_side": settings.vlm.image_max_side,
                "image_source": IMAGE_SOURCE_ORIGINAL,
                "request_identity": request_identity(settings.vlm),
                "request_kind": settings.group_of(kind),
            }
            if json.dumps(key, sort_keys=True) in seen:  # two kinds of one group and role share one entry
                continue
            seen.add(json.dumps(key, sort_keys=True))
            entries.append({"key": key, "method": "isotonic", "x": [0.0, 1.0], "y": [0.0, 1.0]})
    doc: dict[str, Any] = {
        "schema": "vlm_calibration.v2",
        "identity": {"fit_id": "fit-test", "evidence_report": "reports/test.md"},
        "entries": entries,
    }
    doc["sha256"] = body_sha256(doc)
    return doc


def s7s_write_calibration(store: Storage, doc: Mapping[str, Any]) -> None:
    write_bytes(store.backend, CAL_NAME, json.dumps(doc).encode("utf-8"))


def s7s_row(
    cluster: str,
    band: str,
    priority: float | None,
    *,
    ordinal: int | None = 0,
    folder_review: bool = False,
    keyword_p: list[tuple[int, float | None, bool]] | None = None,
    candidates: list[tuple[int, float | None]] | None = None,
    path: str | None = None,
    content: str | None = None,
) -> RoutingRow:
    return RoutingRow(
        cluster_id=cluster,
        content_id=content or f"sha256:{cluster}",
        source_id=SRC,
        relative_path=path or f"{cluster}.png",
        band=band,
        priority=priority,
        concept_ordinal=ordinal,
        n_keywords=None if ordinal is None else len(CONCEPTS[ordinal][1]),
        p_present=None,
        proto_cos_own=None,
        folder_review=folder_review,
        keyword_p=[
            {"keyword_index": i, "p_present": p, "present_by_score": f} for i, p, f in (keyword_p or [])
        ],
        candidates=[
            {
                "source_id": SRC,
                "concept_ordinal": o,
                "folder": CONCEPTS[o][0],
                "p_present": p,
                "via": "topk",
            }
            for o, p in (candidates or [])
        ],
    )


def s7s_tables(rows: list[RoutingRow]) -> list[pa.Table]:
    return [routing_table(rows, "stage-hash-test")]


class S7Inputs:
    """A labelled in-memory provider of `StageInputs` (TEST DOUBLE of `StorageStageInputs`)."""

    def __init__(
        self,
        rows: list[RoutingRow],
        images: Mapping[str, bytes] | None = None,
        *,
        digest: str = "routing-1",
        size: tuple[int, int] = (64, 32),
    ) -> None:
        self.rows, self.digest = rows, digest
        self.images = (
            dict(images) if images is not None else {r.relative_path: image_bytes(size, "PNG") for r in rows}
        )
        self.reads: list[str] = []

    def routing(self) -> tuple[list[pa.Table], str]:
        return s7s_tables(self.rows), self.digest

    def concept(self, source_id: str, ordinal: int) -> ConceptInfo:
        folder, keywords, description = CONCEPTS[ordinal]
        return ConceptInfo(folder, ConceptText(keywords, description))

    def read_image(self, source_id: str, relative_path: str) -> bytes:
        self.reads.append(relative_path)
        return self.images[relative_path]


def prompts_of(received: list[Any]) -> list[str]:
    """The text part of every request the double got, in arrival order."""
    return [r.json["messages"][0]["content"][1]["text"] for r in received]


def only(table_rows: list[dict[str, Any]], **where: Any) -> list[dict[str, Any]]:
    return [r for r in table_rows if all(r[k] == v for k, v in where.items())]


Maker = Callable[..., Any]


def OK(r: Any) -> Reply:  # noqa: N802  (a reply the double gives: raw P_present = 0.7 + 0.15)
    return Reply(200, openai_reply(FOUR))


RAW = 0.85


def uncertain(n: int, *, start: int = 0, ordinal: int = 0) -> list[RoutingRow]:
    """`n` uncertain clusters with strictly decreasing priority, so the queue order is c00, c01, ..."""
    return [s7s_row(f"c{start + i:02d}", "uncertain", 0.9 - 0.01 * i, ordinal=ordinal) for i in range(n)]


def settings_for(
    root: Path,
    store: Storage,
    d: Double,
    *,
    budget: int = 100,
    calibrate: bool = True,
    over: dict[str, Any] | None = None,
) -> StageSettings:
    s = StageSettings.from_config(s7s_config(root, urls={"main": d.url}, budget=budget, over=over), root)
    doc = s7s_calibration_doc(s)
    if calibrate:
        s7s_write_calibration(store, doc)
    return s7s_bind(s, doc)


def calls(store: Storage, chunk_set: str | None = None) -> list[dict[str, Any]]:
    """Every `vlm_calls` row of one chunk set (`None`: the unnamed `vlm/N` layout), written out here on purpose (the ids
    are not taken from `chunk_sets.py`, so a change of the layout shows)."""
    out: list[dict[str, Any]] = []
    i = 0
    while (
        state := store.read_state(
            STAGE,
            shard_id_for("vlm", str(i)) if chunk_set is None else shard_id_for("vlm", chunk_set, str(i)),
        )
    ) is not None:
        key = next(f.key for f in state.files if f.key.endswith("vlm_calls.parquet"))
        out += store.read_table(state, key).to_pylist()
        i += 1
    return out


def by_id(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {r["cluster_id"] + "/" + r["request_kind"] + str(r["keyword_index"]): r for r in rows}
