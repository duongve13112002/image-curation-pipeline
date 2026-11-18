"""Helpers of the silver-step tests (test-only): explicit settings values, labelled client doubles and gold rows.

`ScriptedClient` is a TEST DOUBLE of the S7 client: it answers from a function and calls no model, so a result built
with it is evidence of the step's logic only, never of a teacher's behaviour (AGENTS.md section 5)."""

from __future__ import annotations

import copy
import io
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from PIL import Image

from curation.ground_truth.silver import Candidate, SilverSettings, Teacher
from curation.ground_truth.silver_prompt import FIELD_SPECS, ORDER_FORWARD, ORDER_REVERSE
from curation.vlm.types import OK, REFUSED, SCHEMA_INVALID, Outcome, VlmRequest, VlmResult

TEACHER = Teacher("teacher", "dev-backend", "local", "model-a", "rev-1", "generate", "fp-1")
IMAGES_ID = (
    "crawl-1"  # names the image bytes `read_image` returns (the crawl copy of a scenario in the real command)
)
SOURCE = "src"


def silver_values(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "decision": {"recall_target": 0.9, "review_budget_fraction": 0.2},
        "ground_truth": {
            "intervals": {"method": "wilson", "confidence": 0.95},
            "min_items_per_class": 5,
            "seed": 7,
            "silver": {"max_images": None, "chunk_images": 4, "families": {}},
        },
        "fit": {"confirm": "point_estimate", "false_flag_budget": {"silver": 0.2}},
    }
    for dotted, value in overrides.items():
        cur: Any = values
        *parents, leaf = dotted.split(".")
        for part in parents:
            cur = cur[part]
        cur[leaf] = value
    return copy.deepcopy(values)


def silver_settings(**overrides: Any) -> SilverSettings:
    return SilverSettings.from_values(silver_values(**overrides))


def candidates(n: int, split: str = "dev") -> list[Candidate]:
    return [Candidate(SOURCE, f"f/{i:03d}.jpg", split, ("hoa sen", "Lotus")) for i in range(n)]


def gold_row(path: str, split: str = "dev", tags: Sequence[str] = ("sen",), **over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "occurrence_id": {"source_id": SOURCE, "relative_path": path},
        "split": split,
        "expected_tags": list(tags),
        "tier": "gold",
        "annotator": "user",
        "label_certainty": "gold_exact",
    }
    row.update(over)
    return row


def answer(concept: str = "yes", **over: str) -> dict[str, Any]:
    """A complete teacher answer object; every field is the first-listed neutral option unless overridden."""
    base: dict[str, Any] = {name: options[0] for name, options, _ in FIELD_SPECS}
    base["text_heavy"] = False
    base["concept"] = concept
    base["evidence"] = "test"
    for key, value in over.items():
        base[key] = value
    return base


Script = Callable[
    [str, str], Mapping[str, Any] | str | None
]  # (relative_path, order) -> answer | "refused" | None


def result_of(request: VlmRequest, status: str, parsed: Any) -> VlmResult:
    return VlmResult(
        request_id=request.request_id,
        role=request.role,
        backend="dev-backend",
        provider="local",
        model_id="model-a",
        scoring_mode="generate",
        status=status,
        first_token=None,
        structured=None,
        text=None,
        parsed=parsed,
        warnings=(),
        request_hash="h-" + request.request_id[-40:],
        latency_ms=1.0,
        attempts=1,
        endpoint_index=0,
        usage=None,
        budget_used=1,
        probe=False,
    )


class ScriptedClient:
    """TEST DOUBLE. `script(path, order)` returns the answer object, "refused", or None for a schema-invalid answer;
    `fail_paths` makes the request of those images end in an error, as a spent budget or a dead endpoint would."""

    def __init__(self, script: Script, fail_paths: Sequence[str] = ()) -> None:
        self.script = script
        self.fail_paths = set(fail_paths)
        self.requests: list[VlmRequest] = []

    def run(self, requests: Sequence[VlmRequest]) -> list[Outcome]:
        self.requests.extend(requests)
        out: list[Outcome] = []
        for r in requests:
            _, _, _, path, order = r.request_id.split("|")
            if path in self.fail_paths:
                out.append(Outcome(r.request_id, None, RuntimeError("endpoint down"), 1))
                continue
            got = self.script(path, order)
            if got == "refused":
                out.append(Outcome(r.request_id, result_of(r, REFUSED, None), None, 1))
            elif isinstance(got, Mapping):
                out.append(Outcome(r.request_id, result_of(r, OK, dict(got)), None, 1))
            else:  # None: an answer that does not follow the schema
                out.append(Outcome(r.request_id, result_of(r, SCHEMA_INVALID, None), None, 1))
        return out


class DeadClient:
    """TEST DOUBLE: any call fails the test (a resumed run asks nothing)."""

    def run(self, requests: Sequence[VlmRequest]) -> list[Outcome]:
        raise AssertionError(f"a resumed run must not call the client ({len(requests)} requests)")


def jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 120, 200)).save(buf, format="JPEG")
    return buf.getvalue()


ORDERS = (ORDER_FORWARD, ORDER_REVERSE)
