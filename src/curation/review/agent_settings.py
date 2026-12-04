"""Validated settings of the agent review runner (`review.agents.*`, T-013c, R-034). Every value comes from the profile; a
missing, mistyped, out-of-range or sentinel value is refused with its dotted key (AGENTS.md section 5). The runner is the
`RV` stage of the `review-run` mode: it needs the providers, the budgets and the scratch folder, `review-export` and
`decide` do not read any of it. No model, endpoint, flag or account of any CLI is named in source: the `command` of a
provider is the user's argv template."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from curation.agent_family import family_key
from curation.decision.errors import DecisionConfigError
from curation.decision.settings import block_at, int_at, is_int, text_at, value_at
from curation.profile.sentinels import Sentinel

# protocol-bound: the placeholders of a `command` element; each is replaced by the runner for one attempt
PLACEHOLDERS = ("prompt", "prompt_file", "sheet", "model", "effort", "work_dir")
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
STDIN_MODES = ("prompt", "none")  # protocol-bound: how the prompt reaches the child's standard input
DENIED_ABSENT_MODES = (
    "ignore",
    "fail",
)  # protocol-bound: the two meanings of a missing envelope `denied_key`
SILVER_ANSWER_SCHEMA = (
    "silver_review_answer.v0"  # artifact-bound: contracts/schemas file of a silver judge's answer (T-022c)
)
KEYWORD_ANSWER_SCHEMA = "keyword_visibility_answer.v0"  # artifact-bound: the keyword judge's answer (T-022d)


@dataclass(frozen=True, slots=True)
class Envelope:
    """What a CLI's own JSON envelope must say before its answer is read (an answer after a denied tool call may be a guess)."""

    status_key: (
        str  # the envelope key holding the CLI's own status; absent or not in `ok_values` fails the attempt
    )
    ok_values: tuple[str, ...]  # the status texts that mean the CLI finished its work
    denied_key: str | None  # the envelope key listing refused tool calls; a non-empty value fails the attempt
    # what a missing `denied_key` means (T-P3B): `ignore` (the CLI lists refusals only when there are some) or `fail`;
    # None exactly when `denied_key` is None
    denied_absent: str | None


@dataclass(frozen=True, slots=True)
class ProviderSettings:
    name: str  # the key under `review.agents.providers`
    agent: str  # verbatim, written into `verdicts.agent` and compared with the batches' `exclude_agents`
    annotator_aliases: tuple[str, ...]  # other `annotator` strings of this agent (R-007)
    command: tuple[str, ...]
    stdin: str
    answer_key: str | None
    envelope: Envelope | None  # null: the envelope is not checked
    # T-P3B: null = stderr is not checked; else a stderr holding this text (case-folded) fails the attempt (a provider
    # value: the text a CLI writes on a partial or refused run is the user's to name, never fixed in source)
    stderr_fail_text: str | None
    model: str
    effort: str | None
    timeout_s: float
    concurrency: int
    call_budget: int
    retries: int

    def barred_names(self) -> frozenset[str]:
        """Every string whose presence in a batch's `exclude_agents` bars this provider from the batch."""
        return frozenset((self.agent, *self.annotator_aliases))


@dataclass(frozen=True, slots=True)
class AgentSettings:
    prompt_id: str
    work_dir: Path  # absolute, inside the project root, links resolved
    max_capture_bytes: int
    kill_wait_s: float
    providers: tuple[ProviderSettings, ...]  # profile order = dispatch priority
    verdict_schema: str
    config_hash: (
        str  # of every value above: an attempt records it, so a changed profile is visible in the records
    )
    # T-024: the prompt of the removal-audit batches (`review.audit.prompt_id`); None for the silver and keyword judges
    audit_prompt_id: str | None = None

    @classmethod
    def from_values(
        cls,
        values: Mapping[str, Any],
        project_root: Path,
        *,
        silver: bool = False,
        keyword: bool = False,
    ) -> AgentSettings:
        """`silver=True` (T-022c, the silver disagreement judge) takes the prompt id from `review.silver_judge.prompt_id`
        and the answer schema `SILVER_ANSWER_SCHEMA`; `keyword=True` (T-022d, the keyword-visibility judge) takes
        `review.keyword_judge.prompt_id` and `KEYWORD_ANSWER_SCHEMA`. The providers, budgets and scratch folder are the
        same block for every kind."""
        if silver and keyword:
            raise DecisionConfigError("an agent run is the silver judge or the keyword judge, not both")
        review = block_at(values, "review")
        block = block_at(review, "review.agents", name="agents")
        where = "review.agents"
        if keyword:
            judge = block_at(review, "review.keyword_judge", name="keyword_judge")
            prompt_id = text_at(judge, "review.keyword_judge", "prompt_id")
            prompt_key = "review.keyword_judge.prompt_id"
            verdict_schema = KEYWORD_ANSWER_SCHEMA
        elif silver:
            judge = block_at(review, "review.silver_judge", name="silver_judge")
            prompt_id = text_at(judge, "review.silver_judge", "prompt_id")
            prompt_key = "review.silver_judge.prompt_id"
            verdict_schema = SILVER_ANSWER_SCHEMA
        else:
            prompt_id = text_at(block, where, "prompt_id")
            prompt_key = f"{where}.prompt_id"
            verdict_schema = text_at(review, "review", "verdict_schema")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", prompt_id):
            raise DecisionConfigError(f"{prompt_key} must be a plain file name stem, got {prompt_id!r}")
        audit_prompt_id: str | None = None
        if not (silver or keyword):
            audit_prompt_id = text_at(
                block_at(review, "review.audit", name="audit"), "review.audit", "prompt_id"
            )
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", audit_prompt_id):
                raise DecisionConfigError(
                    f"review.audit.prompt_id must be a plain file name stem, got {audit_prompt_id!r}"
                )
        providers_block = block_at(block, f"{where}.providers", name="providers")
        if not providers_block:
            raise DecisionConfigError(f"{where}.providers needs at least one provider")
        providers = tuple(_provider(name, entry) for name, entry in providers_block.items())
        seen: dict[str, str] = {}
        for p in providers:
            # the family verdicts count by (T-P3BATCH9: `Claude` and `claude` are one)
            key = family_key(p.agent)
            if key in seen:
                raise DecisionConfigError(
                    f"{where}.providers.{p.name}.agent {p.agent!r} is also the agent of {seen[key]!r}: "
                    "verdicts could not tell them apart"
                )
            seen[key] = p.name
        settings = cls(
            prompt_id=prompt_id,
            work_dir=_work_dir(text_at(block, where, "work_dir"), project_root),
            max_capture_bytes=int_at(block, where, "max_capture_bytes", 1),
            kill_wait_s=_seconds(block, where, "kill_wait_s"),
            providers=providers,
            verdict_schema=verdict_schema,
            config_hash="",
            audit_prompt_id=audit_prompt_id,
        )
        body = json.dumps(
            {k: v for k, v in _plain(settings).items() if k != "config_hash"},
            sort_keys=True,
            ensure_ascii=False,
        )
        digest = "sha256:" + hashlib.sha256(b"review.agents.v1\0" + body.encode("utf-8")).hexdigest()
        return replace(settings, config_hash=digest)

    @classmethod
    def from_config(
        cls, config: Any, project_root: Path, *, silver: bool = False, keyword: bool = False
    ) -> AgentSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values), project_root, silver=silver, keyword=keyword)

    def provider(self, name: str) -> ProviderSettings:
        for p in self.providers:
            if p.name == name:
                return p
        raise DecisionConfigError(f"review.agents.providers has no provider {name!r}")


def _plain(settings: AgentSettings) -> dict[str, Any]:
    """The values that decide what an attempt does, as JSON-able data (the work directory is a path, so it is text)."""
    return {
        "prompt_id": settings.prompt_id,
        "audit_prompt_id": settings.audit_prompt_id,
        "work_dir": settings.work_dir.as_posix(),
        "max_capture_bytes": settings.max_capture_bytes,
        "kill_wait_s": settings.kill_wait_s,
        "providers": [
            {
                "name": p.name,
                "agent": p.agent,
                "annotator_aliases": list(p.annotator_aliases),
                "command": list(p.command),
                "stdin": p.stdin,
                "answer_key": p.answer_key,
                "envelope": None
                if p.envelope is None
                else {
                    "status_key": p.envelope.status_key,
                    "ok_values": list(p.envelope.ok_values),
                    "denied_key": p.envelope.denied_key,
                    "denied_absent": p.envelope.denied_absent,
                },
                "stderr_fail_text": p.stderr_fail_text,
                "model": p.model,
                "effort": p.effort,
                "timeout_s": p.timeout_s,
                "concurrency": p.concurrency,
                "call_budget": p.call_budget,
                "retries": p.retries,
            }
            for p in settings.providers
        ],
        "verdict_schema": settings.verdict_schema,
    }


def _seconds(block: Mapping[str, Any], where: str, key: str) -> float:
    value = value_at(block, where, key)
    ok = (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and value == value
        and 0 < value < float("inf")
    )
    if not ok:
        raise DecisionConfigError(f"{where}.{key} must be a number of seconds > 0, got {value!r}")
    return float(value)


def _nullable_text(block: Mapping[str, Any], where: str, key: str) -> str | None:
    if key not in block:
        raise DecisionConfigError(f"{where}.{key} is missing")
    value = block[key]
    if isinstance(value, Sentinel):
        raise DecisionConfigError(f"{where}.{key} still holds the sentinel {value.name!r}")
    if value is None:
        return None
    return text_at(block, where, key)


def _envelope(entry: Mapping[str, Any], where: str, answer_key: str | None) -> Envelope | None:
    """`envelope: null` or `{status_key, ok_values, denied_key, denied_absent}`; every key is refused with its dotted path."""
    at = f"{where}.envelope"
    if "envelope" not in entry:
        raise DecisionConfigError(f"{at} is missing (write null to check no envelope)")
    value = entry["envelope"]
    if isinstance(value, Sentinel):
        raise DecisionConfigError(f"{at} still holds the sentinel {value.name!r}")
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise DecisionConfigError(f"{at} must be null or a mapping, got {value!r}")
    unknown = sorted(set(value) - {"status_key", "ok_values", "denied_key", "denied_absent"})
    if unknown:
        raise DecisionConfigError(f"{at} has the unknown key {unknown[0]!r}")
    if answer_key is None:
        raise DecisionConfigError(
            f"{at} is set but {where}.answer_key is null: there is no envelope object to check"
        )
    status_key = text_at(value, at, "status_key")
    ok = value_at(value, at, "ok_values")
    if not isinstance(ok, list | tuple) or not ok or not all(isinstance(v, str) and v for v in ok):
        raise DecisionConfigError(f"{at}.ok_values must be a non-empty list of non-empty texts, got {ok!r}")
    denied = _nullable_text(value, at, "denied_key")
    keys = [k for k in (status_key, denied, answer_key) if k is not None]
    if len(set(keys)) != len(keys):
        raise DecisionConfigError(
            f"{at}: status_key, denied_key and {where}.answer_key must be different keys"
        )
    absent = _nullable_text(value, at, "denied_absent")
    if denied is None and absent is not None:
        raise DecisionConfigError(
            f"{at}.denied_absent must be null while {at}.denied_key is null, got {absent!r}"
        )
    if denied is not None and absent not in DENIED_ABSENT_MODES:
        raise DecisionConfigError(
            f"{at}.denied_absent must be one of {', '.join(DENIED_ABSENT_MODES)} while {at}.denied_key is set, got {absent!r}"
        )
    return Envelope(status_key=status_key, ok_values=tuple(ok), denied_key=denied, denied_absent=absent)


def _stderr_fail_text(entry: Mapping[str, Any], where: str) -> str | None:
    """null (stderr is not checked) or a text with a visible character; a blank text would match every stderr."""
    value = _nullable_text(entry, where, "stderr_fail_text")
    if value is not None and not value.strip():
        raise DecisionConfigError(f"{where}.stderr_fail_text must be null or a text with a visible character")
    return value


def _provider(name: str, entry: Any) -> ProviderSettings:
    where = f"review.agents.providers.{name}"
    if not isinstance(entry, Mapping):
        raise DecisionConfigError(f"{where} must be a mapping")
    stdin = value_at(entry, where, "stdin")
    if stdin not in STDIN_MODES:
        raise DecisionConfigError(f"{where}.stdin must be one of {', '.join(STDIN_MODES)}, got {stdin!r}")
    command = value_at(entry, where, "command")
    if (
        not isinstance(command, list | tuple)
        or not command
        or not all(isinstance(c, str) and c for c in command)
    ):
        raise DecisionConfigError(
            f"{where}.command must be a non-empty list of non-empty texts, got {command!r}"
        )
    aliases = value_at(entry, where, "annotator_aliases")
    if not isinstance(aliases, list | tuple) or not all(isinstance(a, str) and a.strip() for a in aliases):
        raise DecisionConfigError(
            f"{where}.annotator_aliases must be a list of non-empty texts, got {aliases!r}"
        )
    budget = value_at(
        entry, where, "call_budget"
    )  # a sentinel (`ask_user`) is refused with its name by `value_at`
    if not is_int(budget) or budget < 0:
        raise DecisionConfigError(f"{where}.call_budget must be an integer >= 0, got {budget!r}")
    effort = _nullable_text(entry, where, "effort")
    used = {m for element in command for m in _PLACEHOLDER.findall(element)}
    unknown = sorted(used - set(PLACEHOLDERS))
    if unknown:
        raise DecisionConfigError(
            f"{where}.command uses the unknown placeholder {{{unknown[0]}}}; known: "
            + ", ".join("{" + p + "}" for p in PLACEHOLDERS)
        )
    if "effort" in used and effort is None:
        raise DecisionConfigError(f"{where}.command uses {{effort}} but {where}.effort is null")
    delivers = stdin == "prompt" or bool(used & {"prompt", "prompt_file"})
    if not delivers:
        raise DecisionConfigError(
            f"{where}: the prompt never reaches the agent (stdin is 'none' and the command has no {{prompt}} "
            "or {prompt_file})"
        )
    if stdin == "prompt" and "prompt" in used:
        raise DecisionConfigError(
            f"{where}: the prompt is given twice (stdin 'prompt' and {{prompt}} in the command)"
        )
    answer_key = _nullable_text(entry, where, "answer_key")
    return ProviderSettings(
        name=name,
        agent=text_at(entry, where, "agent"),
        annotator_aliases=tuple(aliases),
        command=tuple(command),
        stdin=stdin,
        answer_key=answer_key,
        envelope=_envelope(entry, where, answer_key),
        stderr_fail_text=_stderr_fail_text(entry, where),
        model=text_at(entry, where, "model"),
        effort=effort,
        timeout_s=_seconds(entry, where, "timeout_s"),
        concurrency=int_at(entry, where, "concurrency", 1),
        call_budget=int(budget),
        retries=int_at(entry, where, "retries", 0),
    )


def _work_dir(text: str, project_root: Path) -> Path:
    """The scratch folder, absolute, with links resolved: a path outside the project root is refused (AGENTS.md section 6)."""
    root = project_root.resolve()
    path = Path(text)
    resolved = (path if path.is_absolute() else root / path).resolve()
    if not resolved.is_relative_to(root):
        raise DecisionConfigError(f"review.agents.work_dir {text!r} resolves outside the project root")
    return resolved
