"""Errors of the per-folder probe (T-032). Every message names the dotted profile key or the stage it is about."""

from __future__ import annotations


class ProbeError(Exception):
    """Base of the probe errors."""


class ProbeConfigError(ProbeError, ValueError):
    """A `concepts.probe`, `router.probe` or `decision.probe` value is missing or invalid."""


class ProbeInputError(ProbeError):
    """An input of the probe stage (S3 concepts, S2 embeddings, S4 clusters) is missing or not current."""


class ProbeStale(ProbeInputError):
    """A committed probe shard is not the result of the current inputs and settings: rerun `score`."""


class ProbeNotConverged(ProbeError):
    """The batched logistic solver did not reach `concepts.probe.tolerance` within `concepts.probe.max_iter`."""


class ProbeCalibratorError(ProbeError):
    """The fitted probe calibrator (`probe_calibrator.v0`) is missing, malformed or fitted for other settings."""
