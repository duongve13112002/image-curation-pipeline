"""Stage S6: the router (docs/stages/S6-router.md). Puts each cluster into a band (`present`, `absent`, `uncertain`,
`partial`, `general_only`) from calibrated probabilities, so the VLM of S7 runs only where the cheap signals cannot decide.
Every limit and the calibrator are fitted values (R-004): the stage refuses while one is a `fit_from_*` sentinel."""

from __future__ import annotations

from .bands import ABSENT, GENERAL_ONLY, PARTIAL, PRESENT, UNCERTAIN, Evidence, assign_band, priority
from .calibrator import Calibrator, load_calibrator, parse_calibrator
from .errors import CalibratorError, RouterConfigError, RouterError, RouterInputError, RouterPopulationError
from .inputs import REP_FILE, REP_SHARD, REP_STAGE, RouterInputs, StorageInputs, reps_from_rows
from .run import (
    RELATIONS_ABSENT,
    REPRESENTATIVE_UNROUTED,
    RouterSummary,
    RoutingReader,
    ShardResult,
    read_routing,
    related_pairs_from_table,
    run_router,
)
from .settings import RouterSettings
from .tables import ROUTING_FILE, ROUTING_SCHEMA, STAGE

__all__ = [
    "ABSENT",
    "GENERAL_ONLY",
    "PARTIAL",
    "PRESENT",
    "RELATIONS_ABSENT",
    "REPRESENTATIVE_UNROUTED",
    "REP_FILE",
    "REP_SHARD",
    "REP_STAGE",
    "ROUTING_FILE",
    "ROUTING_SCHEMA",
    "STAGE",
    "UNCERTAIN",
    "Calibrator",
    "CalibratorError",
    "Evidence",
    "RouterConfigError",
    "RouterError",
    "RouterInputError",
    "RouterPopulationError",
    "RouterInputs",
    "RouterSettings",
    "RouterSummary",
    "RoutingReader",
    "ShardResult",
    "StorageInputs",
    "assign_band",
    "load_calibrator",
    "parse_calibrator",
    "priority",
    "read_routing",
    "related_pairs_from_table",
    "reps_from_rows",
    "run_router",
]
