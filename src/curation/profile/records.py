"""Row schemas of the decision record and the manifest (contracts/README.md#tables and #manifest).

Built from the same node classes and enums as the profile, so a name or an enum value exists once.
"""

from __future__ import annotations

from .enums import FLAGS, MANIFEST_EXTRA_COLUMNS, OUTCOMES, REASON_CODES
from .model import enum, obj, text
from .spec import Bool, ListOf, Num, Obj, Str

# protocol-bound: `content_id` is `sha256:<hex>` (contracts/README.md#identity); `config_hash` uses the same form.
HASH_PATTERN = r"sha256:[0-9a-f]{64}"


def _decision() -> Obj:
    return obj(
        occurrence_id=obj(source_id=Str(kind="filename"), relative_path=text()),
        run_id=text(),
        content_id=Str(pattern=HASH_PATTERN, nullable=True),
        cluster_id=Str(pattern=HASH_PATTERN, nullable=True),
        outcome=enum(*OUTCOMES),
        tags=ListOf(item=text()),
        flags=ListOf(item=enum(*FLAGS), unique=True),
        reasons=ListOf(item=enum(*REASON_CODES), unique=True),
        model_ids=ListOf(item=text()),
        generated_tags=ListOf(item=text()),
        config_hash=Str(pattern=HASH_PATTERN),
        stage_hash=Str(pattern=HASH_PATTERN),
    )


def _manifest() -> Obj:
    return obj(
        _optional=(*MANIFEST_EXTRA_COLUMNS, "aesthetic_score"),
        relative_path=text(),
        remove=Bool(),
        # decision 152: one keyword per element, verbatim; `[]` is the only untagged value (never null)
        tags=ListOf(item=text(), unique=True),
        # T-NOREVIEW (decision 291): always written; true when S8 kept the image in doubt (filterable at training time)
        uncertain=Bool(),
        generated_tags=ListOf(item=text()),
        aesthetic_score=Num(nullable=True),
        outcome=enum(*OUTCOMES),
        reasons=ListOf(item=enum(*REASON_CODES)),
        # T-013: null for a file that was never decoded (`non_image`, `unprocessed`), as in `decisions.content_id`
        content_id=Str(pattern=HASH_PATTERN, nullable=True),
        run_id=text(),
        config_hash=Str(pattern=HASH_PATTERN),
    )


DECISION_SPEC: Obj = _decision()
MANIFEST_SPEC: Obj = _manifest()
