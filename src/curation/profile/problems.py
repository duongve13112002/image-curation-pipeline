"""Problems found while loading a profile, and the context that collects them all in one pass."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .yamlio import Mark


@dataclass(frozen=True, slots=True)
class Problem:
    """One refusal reason: a class (`code`), the key path, the message and where the value came from."""

    code: str
    path: str
    message: str
    mark: Mark | None = None

    def format(self) -> str:
        where = f"{self.mark}: " if self.mark is not None else ""
        key = f"{self.path}: " if self.path else ""
        return f"{where}{key}{self.message} [{self.code}]"


class ProfileError(Exception):
    """The profile is refused; every problem is listed, none is hidden behind the first."""

    def __init__(self, problems: list[Problem]) -> None:
        self.problems: tuple[Problem, ...] = tuple(problems)
        super().__init__(
            f"profile refused: {len(problems)} problem(s)\n" + "\n".join(p.format() for p in problems)
        )


@dataclass(frozen=True, slots=True)
class PathUse:
    """A configured path or location seen by the validator; resolved and contained by `rules`."""

    path: str
    kind: str
    text: str
    mark: Mark


@dataclass(frozen=True, slots=True)
class ChainFile:
    """What one file of the `extends` chain says about itself (T-DEVPROV): its display name, its own `purpose` text (None when it
    sets none), whether it sets a `fitted` block and whether that block declares `production_use`."""

    name: str
    purpose: str | None
    sets_fitted: bool
    production_use: bool


@dataclass
class Ctx:
    """Collects problems, sentinel positions, value origins and path uses during one validation."""

    schema_dir: Path | None = None
    profile_mode: str | None = None
    problems: list[Problem] = field(default_factory=list)
    sentinels: list[tuple[str, str, Mark]] = field(default_factory=list)
    marks: dict[str, Mark] = field(default_factory=dict)
    path_uses: list[PathUse] = field(default_factory=list)
    # the validated values the parent files of the file holding `fitted` give each key, as {dotted path: value} (a sentinel
    # stays a `Sentinel`); filled by the loader, None = unknown, so the fit record rule stays strict. A key whose value
    # equals its inherited default is no fitted claim; a fit-written key is a sentinel there (T-REFITFIX)
    inherited: dict[str, Any] | None = None
    # the files of the chain, root-most first (T-DEVPROV); filled by the loader, None = unknown, which refuses a
    # `fitted.production_use` block because the chain cannot be checked
    fitted_chain: tuple[ChainFile, ...] | None = None
    # {dotted key: sentinel name} of the fit-written sentinels the chain root holds (T-RESID); filled by the loader, None =
    # unknown (a one-file profile has no root apart from itself), which skips the hand-copy rule
    root_fit_sentinels: dict[str, str] | None = None

    def error(self, code: str, path: str, mark: Mark | None, message: str) -> None:
        self.problems.append(Problem(code, path, message, mark))

    def fork(self) -> Ctx:
        return Ctx(schema_dir=self.schema_dir)

    def absorb(self, other: Ctx) -> None:
        self.problems.extend(other.problems)
        self.sentinels.extend(other.sentinels)
        self.marks.update(other.marks)
        self.path_uses.extend(other.path_uses)
