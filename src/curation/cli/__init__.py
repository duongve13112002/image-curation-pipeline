"""`python -m curation <mode>` (T-013a): one entry point for the run modes of docs/execution.md. Imports no stage and no model
library at module level (the decode workers re-import the launching module)."""

from .main import main

__all__ = ["main"]
