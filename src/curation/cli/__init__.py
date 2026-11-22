"""`python -m curation <mode>` (T-013a): one entry point for the run modes of docs/execution.md. Imports no stage and no model
library at module level (the decode workers re-import the launching module). `entry` is the process entry (the `curate`
script, `python -m curation`); `main` is the in-process contract and never hard-exits; `pending` is the command body a
forced `main` left cleaning up."""

from .main import entry, main, pending, pending_notices

__all__ = ["entry", "main", "pending", "pending_notices"]
