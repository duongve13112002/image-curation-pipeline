"""Errors of the ground-truth builder. Each message names the key, file or folder that caused it."""

from __future__ import annotations


class GroundTruthError(Exception):
    """Base class: every refusal of the builder."""


class GroundTruthConfigError(GroundTruthError):
    """A `ground_truth.*` or `input.folder_mode.*` value is missing, of the wrong type or out of range.

    Raised before any file is written."""


class GoldError(GroundTruthError):
    """The gold folders cannot be read as specified (a link, a nested folder, a missing root)."""


class GoldChangedError(GoldError):
    """A gold file changed while a build was reading it: nothing is committed."""


class BuildError(GroundTruthError):
    """A scenario cannot be built as configured (for example an unwritable image format)."""


class SilverError(GroundTruthError):
    """The silver-label step cannot run or read as specified (missing input, a chunk whose calls failed)."""


class TeacherRejected(SilverError):
    """The teacher failed its gold check: no silver label is accepted from this run (R-007, decision 55)."""


class SameFamilyError(SilverError):
    """A scorer was about to be measured on silver labels written by its own model family (R-007)."""
