"""The agent judge of keyword visibility (T-022d, R-034, R-007, decision 182).

`keyword_review.export_keyword_review` writes `review/<run>/keyword-<n>.parquet` (one row per gold image of a multi-keyword
folder, with its folder's keywords) and its numbered contact sheet. This module gives each sheet to the agent CLIs of
`review.agents.providers` (the T-013c runner through the `_Runner` hooks, as the silver judge does: process, ownership, budget,
records and recovery are its code, not a copy) and writes one judgment file per (sheet, judge):
`keyword-verdicts-<n>-<agent key>.parquet`, one row per (image, keyword) with the judge's value, its agent, model, effort, the
prompt id and hash and the sheet.

A judge answers `visible`, `not_visible` or `unsure` for every keyword of every image (`keyword_visibility_answer.v0`). The
keywords are data in the question, never instructions. Several judges are a profile change: every provider that may judge a
sheet must answer it, each in its own file, and `keyword_agent_labels.import_keyword_judgments` accepts a value only when at
least `review.keyword_judge.min_judges` judges answered and all named the same one.
"""

from __future__ import annotations

import json
import threading
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa

from curation.agent_family import barred as family_barred
from curation.decision.errors import DecisionConfigError
from curation.decision.settings import block_at, int_at
from curation.review.agent_settings import AgentSettings, ProviderSettings
from curation.review.answer import AnswerError, check_stderr, pick
from curation.review.export import _put_table, numbered, read_parquet, review_prefix
from curation.review.process import EXIT, ChildResult
from curation.review.run import (
    ANSWERED,
    OUTPUT_TRUNCATED,
    RunReport,
    SheetChanged,
    _Batch,
    _now,
    _Runner,
    load_attempts,
    model_family_barred,
)
from curation.review_paths import DISPATCH_KEYWORD, KEYWORD_VERDICT_FILE
from curation.storage import Storage

from .judgment_seal import binding_of, make_seal, seal_key, sheet_digest
from .keyword_review import KEYWORD_BATCH_FILE, KeywordJudgingError, sheet_identity
from .silver import family_of
from .silver_judge import UNSURE, agent_key
from .silver_review import _put

VISIBLE, NOT_VISIBLE = "visible", "not_visible"  # protocol-bound: the two values that become a label
VALUES = (VISIBLE, NOT_VISIBLE, UNSURE)  # protocol-bound: `keyword_visibility_answer.v0`
SCHEMA_ID = "keyword_visibility_answer.v0"  # protocol-bound: contracts/schemas

_S = pa.string()
JUDGMENT_SCHEMA = pa.schema(
    [
        pa.field("batch_id", _S, nullable=False),
        pa.field("sheet_index", pa.int32(), nullable=False),
        pa.field("source_id", _S, nullable=False),
        pa.field("relative_path", _S, nullable=False),
        pa.field("split", _S, nullable=False),
        pa.field("keyword_index", pa.int32(), nullable=False),  # the position in the batch row's `keywords`
        pa.field("keyword", _S, nullable=False),  # verbatim, copied from the batch row
        pa.field("value", _S, nullable=False),  # visible | not_visible | unsure
        pa.field(
            "agent", _S, nullable=False
        ),  # the judge, verbatim from `review.agents.providers.<name>.agent`
        pa.field("model", _S, nullable=False),
        # the judge's family: the profile's name for its model (`ground_truth.silver.families`, else the model id itself), so a
        # selection of labels by judge family never has to guess it from a model name
        pa.field("family", _S, nullable=False),
        pa.field("effort", _S),
        pa.field("prompt_id", _S, nullable=False),
        pa.field("prompt_hash", _S, nullable=False),  # SHA-256 of the prompt file
        pa.field("schema_id", _S, nullable=False),
        pa.field("sheet_file", _S, nullable=False),
        pa.field("keyword_run_id", _S, nullable=False),
        pa.field("content_id", _S, nullable=False),  # of the judged image, copied from the batch row
        pa.field("judged_at", _S, nullable=False),
        pa.field("evidence", _S),
    ]
)


def keyword_families(values: Mapping[str, Any]) -> dict[str, str]:
    """`ground_truth.silver.families`: model id -> family name (the one mapping of the project, R-007). A model id with no entry is its
    own family and the run goes on with one warning for that id (decisions 190 and 235)."""
    truth = block_at(values, "ground_truth")
    silver = block_at(truth, "ground_truth.silver", name="silver")
    families = silver.get("families")
    if not isinstance(families, Mapping) or not all(
        isinstance(k, str) and isinstance(v, str) and v for k, v in families.items()
    ):
        raise DecisionConfigError("ground_truth.silver.families must map model ids to non-empty family names")
    return dict(families)


def min_judges_of(values: Mapping[str, Any], ags: AgentSettings) -> int:
    """`review.keyword_judge.min_judges`: how many judges of DIFFERENT families must have answered a keyword before it can become
    a label (decision 184). An integer from 1 up to the number of distinct families among the configured providers (a larger
    number could never be met, and two agent names on one model are one judge), else refused."""
    review = block_at(values, "review")
    block = block_at(review, "review.keyword_judge", name="keyword_judge")
    n = int_at(block, "review.keyword_judge", "min_judges", 1)
    if n > len(ags.providers):
        raise DecisionConfigError(
            f"review.keyword_judge.min_judges is {n} but review.agents.providers has {len(ags.providers)}: "
            "no label could ever be accepted"
        )
    families = keyword_families(values)
    independent = {family_of(p.model, families) for p in ags.providers}
    if n > len(independent):
        raise DecisionConfigError(
            f"review.keyword_judge.min_judges is {n} but the providers' models are of {len(independent)} family(ies) "
            f"{sorted(independent)}: judges of one family are one judge (decision 184)"
        )
    return n


def judge_identity(row: Mapping[str, Any]) -> dict[str, Any]:
    """The judge as the judgment rows and the seal both name it."""
    return {k: row[k] for k in ("agent", "model", "family", "effort", "prompt_id")}


def questions_of(rows: Sequence[Mapping[str, Any]]) -> list[list[Any]]:
    """What a sheet asks, in the sheet's order: per numbered item its image and keywords. Hashed into the seal and the binding."""
    return [
        [r["sheet_index"], r["source_id"], r["relative_path"], r["content_id"], list(r["keywords"])]
        for r in sorted(rows, key=lambda r: r["sheet_index"])
    ]


def judgment_files(store: Storage, prefix: str) -> dict[int, dict[str, str]]:
    """The judgment files under `prefix`: batch number -> agent key -> storage key."""
    found: dict[int, dict[str, str]] = defaultdict(dict)
    for page in store.list_pages(prefix):
        for item in page.items:
            folder, _, name = item.key.rpartition("/")
            m = KEYWORD_VERDICT_FILE.fullmatch(name)
            if m is not None and folder == prefix:
                found[int(m.group(1))][m.group(2)] = item.key
    return dict(found)


def judgment_rows(
    answer: Mapping[str, Any],
    batch: pa.Table,
    provider: ProviderSettings,
    *,
    prompt_id: str,
    prompt_hash: str,
    judged_at: datetime,
    family: str,
    binding: str,
) -> list[dict[str, Any]]:
    """The `JUDGMENT_SCHEMA` rows of a schema-valid answer: one per (image, keyword). The answer names numbers and keyword
    indexes; the image and the keyword text come from the batch row, the identity columns from the profile and the clock. The
    answer must echo the batch's `binding` (so it was made for this run, sheet and question list) and cover exactly the batch's
    numbers and, for each, exactly its keyword indexes, each once."""
    rows = batch.to_pylist()
    batch_id = str(rows[0]["batch_id"])
    if answer["batch_id"] != batch_id:
        raise AnswerError(
            "answer_mismatch", f"batch_id {answer['batch_id']!r} is not the batch's {batch_id!r}"
        )
    if answer["binding"] != binding:
        raise AnswerError(
            "answer_mismatch", "the answer's binding is not the one the batch gave: another sheet's answer"
        )
    given: dict[int, list[Mapping[str, Any]]] = {}
    for j in answer["judgments"]:
        n = j["sheet_index"]
        if n in given:
            raise AnswerError("answer_mismatch", f"sheet_index {n} is answered twice")
        given[n] = j["answers"]
    numbers = {r["sheet_index"] for r in rows}
    if set(given) != numbers:
        raise AnswerError(
            "answer_mismatch",
            "the answer must cover exactly the batch's numbers "
            f"(missing {sorted(numbers - set(given))[:8]}, not in the batch {sorted(set(given) - numbers)[:8]})",
        )
    stamp = judged_at.isoformat()
    out: list[dict[str, Any]] = []
    for row in sorted(rows, key=lambda r: r["sheet_index"]):
        n = row["sheet_index"]
        words: list[str] = list(row["keywords"])
        answers: dict[int, Mapping[str, Any]] = {}
        for a in given[n]:
            k = a["keyword_index"]
            if k in answers:
                raise AnswerError("answer_mismatch", f"sheet_index {n}: keyword_index {k} is answered twice")
            answers[k] = a
        if sorted(answers) != list(range(len(words))):
            raise AnswerError(
                "answer_mismatch",
                f"sheet_index {n}: the keyword indexes answered {sorted(answers)} are not the listed 0..{len(words) - 1}",
            )
        for k, word in enumerate(words):
            value = answers[k]["value"]
            if value not in VALUES:
                raise AnswerError(
                    "answer_mismatch", f"sheet_index {n}: {value!r} is not one of {list(VALUES)}"
                )
            out.append(
                {
                    "batch_id": batch_id,
                    "sheet_index": n,
                    "source_id": row["source_id"],
                    "relative_path": row["relative_path"],
                    "split": row["split"],
                    "keyword_index": k,
                    "keyword": word,
                    "value": value,
                    "agent": provider.agent,
                    "model": provider.model,
                    "family": family,
                    "effort": provider.effort,
                    "prompt_id": prompt_id,
                    "prompt_hash": prompt_hash,
                    "schema_id": SCHEMA_ID,
                    "sheet_file": row["sheet_file"],
                    "keyword_run_id": row["keyword_run_id"],
                    "content_id": row["content_id"],
                    "judged_at": stamp,
                    "evidence": answers[k].get("evidence"),
                }
            )
    return out


class _KeywordRunner(_Runner):
    """The keyword sheets: `keyword-<n>.parquet`, answered per judge by `keyword-verdicts-<n>-<agent key>.parquet`."""

    dispatch_dir = DISPATCH_KEYWORD
    batch_file = KEYWORD_BATCH_FILE

    def __init__(
        self,
        store: Storage,
        ags: AgentSettings,
        run_id: str,
        project_root: Path,
        now: Any,
        cancel: threading.Event,
        families: Mapping[str, str],
    ) -> None:
        super().__init__(store, ags, run_id, project_root, now, cancel)
        self.families = dict(families)

    def _binding(self, batch: _Batch) -> tuple[str, Any]:
        """The binding token and the question list of a sheet (the seal and the prompt both carry them)."""
        rows = batch.table.to_pylist()
        questions = questions_of(rows)
        sheet_file, sheet_sha256 = sheet_identity(rows)
        return binding_of(
            self.run_id, str(rows[0]["batch_id"]), sheet_file, sheet_sha256, questions
        ), questions

    def _sheet_bytes(self, batch: _Batch, sheet_key: str) -> bytes:
        """The sheet the judge is shown must be the bytes exported (review round 2): a replaced sheet is never judged."""
        try:
            _, want = sheet_identity(batch.table.to_pylist())
        except KeywordJudgingError as exc:
            raise SheetChanged(str(exc)) from exc
        data = super()._sheet_bytes(batch, sheet_key)
        if sheet_digest(data) != want:
            raise SheetChanged(
                f"{sheet_key} is not the sheet exported for batch {batch.number} (hash differs)"
            )
        return data

    def _tag(self, p: ProviderSettings) -> str:
        return agent_key(p.agent)

    def _answered_tags(self) -> dict[int, set[str]]:
        return {n: set(tags) for n, tags in judgment_files(self.store, self.prefix).items()}

    def _complete(self, n: int) -> bool:
        eligible = self._eligible(n)
        return bool(eligible) and all(self._tag(p) in self.answered_by[n] for p in eligible)

    def _prompt(self, batch: _Batch, sheet: Path) -> str:
        items = [
            {
                "sheet_index": row["sheet_index"],
                "keywords": [{"keyword_index": k, "keyword": w} for k, w in enumerate(row["keywords"])],
            }
            for row in batch.table.to_pylist()
        ]
        body = {
            "batch_id": str(batch.table["batch_id"][0].as_py()),
            "binding": self._binding(batch)[0],
            "sheet_image": sheet.as_posix(),
            "items": items,
        }
        return (
            self.template.rstrip("\n")
            + "\n\nBatch:\n"
            + json.dumps(body, ensure_ascii=False, indent=1)
            + "\n"
        )

    def _verdict_key(self, number: int, agent: str) -> str:
        return f"{self.prefix}/keyword-verdicts-{number}-{agent_key(agent)}.parquet"

    def _judge(self, p: ProviderSettings, batch: _Batch, result: ChildResult) -> tuple[str, str]:
        if result.outcome != EXIT:
            return result.outcome, "" if result.error is None else result.error
        if result.returncode != 0:
            return "nonzero_exit", f"exit code {result.returncode}"
        if result.stdout_truncated:
            return OUTPUT_TRUNCATED, f"standard output is longer than {self.ags.max_capture_bytes} bytes"
        binding, questions = self._binding(batch)
        family = family_of(p.model, self.families)
        try:
            check_stderr(p, result.stderr, result.stderr_truncated)
            answer = pick(result.stdout, p.answer_key, self.validator, p.envelope)
            rows = judgment_rows(
                answer,
                batch.table,
                p,
                prompt_id=self.ags.prompt_id,
                prompt_hash=self.prompt_sha,
                judged_at=self.now(),
                family=family,
                binding=binding,
            )
        except AnswerError as exc:
            return exc.code, str(exc)[:300]
        key = self._verdict_key(batch.number, p.agent)
        table = pa.Table.from_pylist(rows, schema=JUDGMENT_SCHEMA)
        first = batch.table.slice(0, 1).to_pylist()[0]
        sheet_file, sheet_sha256 = sheet_identity([first])
        seal = make_seal(
            run_id=self.run_id,
            batch_id=str(first["batch_id"]),
            sheet_file=sheet_file,
            sheet_sha256=sheet_sha256,
            questions=questions,
            judge=judge_identity(rows[0]),
            prompt_hash=self.prompt_sha,
            answer=answer,
            rows=table.to_pylist(),
        )
        _put(
            self.store, seal_key(key), seal
        )  # the seal first: the parquet below is what marks the sheet answered
        _put_table(self.store, key, table)
        return ANSWERED, ""


def run_keyword_judge(
    store: Storage,
    ags: AgentSettings,
    run_id: str,
    *,
    project_root: Path,
    families: Mapping[str, str],
    now: Any = None,
    cancel: threading.Event | None = None,
) -> RunReport:
    """Give every keyword sheet of the run to each judge that may judge it and has not (T-013c runner). `ags` must be the
    keyword settings (`AgentSettings.from_config(config, root, keyword=True)`); `families` is `keyword_families(values)` (each
    judgment records its judge's family). `cancel` stops every running child."""
    runner = _KeywordRunner(
        store, ags, run_id, project_root, now or _now, cancel or threading.Event(), families
    )
    runner.resolve_executables()
    runner.load()
    runner.dispatch()
    return runner.finish()


def plan_keyword_judge(
    store: Storage, ags: AgentSettings, run_id: str, *, families: Mapping[str, str] | None = None
) -> list[str]:
    """What a run would do now, read only (no executable is resolved, no recorded call is touched): the sheets, the calls each
    provider still has to make, and what its budget allows."""
    prefix = review_prefix(run_id)
    batches = numbered(store, prefix, KEYWORD_BATCH_FILE)
    answered = {n: set(t) for n, t in judgment_files(store, prefix).items()}
    spent: dict[str, int] = defaultdict(int)
    for a in load_attempts(store, prefix, DISPATCH_KEYWORD).values():
        assert a.started is not None
        spent[str(a.started["provider"])] += 1
    lines = [f"keyword judge plan for run {run_id}: {len(batches)} sheet(s)"]
    todo: dict[str, int] = defaultdict(int)
    for n in sorted(batches):
        table = read_parquet(store, batches[n])
        questions = sum(len(r) for r in table["keywords"].to_pylist())
        barred = {a for row in table["exclude_agents"].to_pylist() for a in row}
        eligible = [
            p
            for p in ags.providers
            if not family_barred(p.barred_names(), barred)
            and (families is None or model_family_barred(p.model, barred, families) is None)
        ]
        need = [p for p in eligible if agent_key(p.agent) not in answered.get(n, set())]
        for p in need:
            todo[p.name] += 1
        lines.append(
            f"  sheet {n}: {table.num_rows} image(s), {questions} keyword question(s); eligible {[p.name for p in eligible]}; "
            f"still to judge {[p.name for p in need]}"
        )
    for p in ags.providers:
        allowed = max(0, p.call_budget - spent[p.name])
        lines.append(
            f"  provider {p.name} (agent {p.agent}, model {p.model}, effort {p.effort}): {todo[p.name]} call(s) needed, "
            f"{spent[p.name]} on record of {p.call_budget} budgeted, would send {min(todo[p.name], allowed)} now"
        )
    return lines


__all__ = [
    "JUDGMENT_SCHEMA",
    "NOT_VISIBLE",
    "SCHEMA_ID",
    "UNSURE",
    "VALUES",
    "VISIBLE",
    "agent_key",
    "judge_identity",
    "judgment_files",
    "judgment_rows",
    "keyword_families",
    "min_judges_of",
    "questions_of",
    "plan_keyword_judge",
    "run_keyword_judge",
]
