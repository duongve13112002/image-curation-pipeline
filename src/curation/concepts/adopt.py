"""Stage-hash components of S3 scoring, `concept_scores` (T-ADOPTSTALE, decision 265).

`config` holds the query, pooling, rule and scale keys of `ConceptsSettings.scores_view()`. The two models (`main`,
`text`) are identity. A change of `queries`, `pooling`, `query_text` or `rules` also changes the global `concepts` and
`concept_stats` stages, which always rerun and get new attempts; the scoring input digest binds those attempts
(`plan.scores_digest`), so no scoring shard matches and none is kept: the digest, not this classification, protects them.
Only `top_k` and `mad_scale` can leave every attempt alone, and then the kept shards hold scores made with the old values
(the run report counts them). Any other key of the view is identity until it is listed here.
"""

from __future__ import annotations

from curation.storage.adopt import FORMAT_PREFIX, MODEL_PREFIX, StageAdoption, build_parts

from . import plan
from .settings import ConceptsSettings
from .tables import STAGE_SCORES

STAGE = STAGE_SCORES  # the state stage name
MODEL_KEYS = frozenset({"main", "text"})
CONFIG_KEYS = frozenset({"queries", "pooling", "query_text", "rules", "top_k", "mad_scale"})


def hash_parts(settings: ConceptsSettings, versions: dict[str, str] | None = None) -> dict[str, str]:
    """Components of the `concept_scores` stage hash (`plan.stage_hash(settings, STAGE_SCORES)`)."""
    view = settings.scores_view()
    identity = {}
    for key, value in view.items():
        if key in MODEL_KEYS:
            identity[f"{MODEL_PREFIX}{key}"] = value
        elif key not in CONFIG_KEYS:
            identity[f"{FORMAT_PREFIX}{key}"] = value
    return build_parts(
        config={k: v for k, v in view.items() if k in CONFIG_KEYS},
        identity=identity,
        libraries=versions if versions is not None else plan.library_versions(settings),
        code=plan.CODE_VERSION,
    )


def adoption_of(settings: ConceptsSettings, versions: dict[str, str] | None = None) -> StageAdoption | None:
    if STAGE not in settings.adopt_stale_config:
        return None
    return StageAdoption.of(hash_parts(settings, versions))
