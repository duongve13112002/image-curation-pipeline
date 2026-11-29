"""The S8 settings and inputs of the profile as check (d) needs them (T-E2EAPPLY; the composition root the T-013a note
promised). The apply command builds them exactly as `decide` does (`curation.cli.compose`: one shared helper), over the
read-only view, so check (d) hashes the inputs S9 hashed. A profile whose S8 settings or chain cannot be built is
refused: a manifest nobody proved current is never acted on (R-002)."""

from __future__ import annotations

from typing import Any

from curation.concepts import ConceptsConfigError, ConceptsError, ConceptsStale
from curation.decision import DecisionError
from curation.decode import DecodeConfigError, IndexStale
from curation.dedup import DedupConfigError
from curation.flags import FlagsError
from curation.gpu_pass.settings import GpuPassConfigError
from curation.storage import Storage, StorageError
from curation.vlm.errors import VlmConfigError

from .currency import S8Check
from .errors import ApplyRefused

# the stage errors a settings builder or a chain reader raises for a profile or data root that is not ready; anything else
# is a defect and propagates
_NOT_READY = (
    ConceptsConfigError,
    ConceptsError,
    ConceptsStale,
    DecisionError,
    DecodeConfigError,
    DedupConfigError,
    FlagsError,
    GpuPassConfigError,  # S2 settings, built inside `ConceptsSettings`
    IndexStale,
    StorageError,
    VlmConfigError,  # the relation labeler role of S3
)


def build_s8_check(store: Storage, config: Any) -> S8Check:
    """`S8Check` of the profile over `store` (the command's `ReadOnlyExport`); `adopted` is given when the profile lists
    `runtime.adopt_stale_config` stages."""
    from curation.cli.compose import adopted_states, decision_inputs, decision_parts

    try:
        settings, concepts = decision_parts(config)
        inputs = decision_inputs(store, config, settings, concepts)
        adopted = adopted_states(store, config, concepts)
    except _NOT_READY as exc:
        raise ApplyRefused(
            f"check (d) needs the S8 settings and inputs of the profile and they cannot be built ({exc}); "
            "make the profile ready for `decide` and rerun `decide` (S9), then plan again"
        ) from exc
    return S8Check(settings, inputs, adopted)
