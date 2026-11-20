"""The `vlm` source of the `aesthetic_score` column (T-AESSCORE phase B2, decision 379).

The configured VLM (`vlm.roles.<aesthetic.vlm.role>`, whatever backend the profile binds; no model or provider is named here,
S44) rates each image on ordered letter levels with a versioned prompt file; a fitted artifact maps the stored letter answer
to one score. Three parts, none of them calls the network at export time:

- the assets: the prompt file and the fitted letter scores, each pinned by SHA-256 and checked against the role and backend;
- the answer store `aesthetic_vlm` (one Parquet shard per commit, written by the stage in `vlm_stage.py`, resumable);
- the read side S9 uses: stored answer -> score, or null with a reason (no answer yet, a failed or refused call, another
  answer mode). A score is never guessed: a missing answer stays null.

The ask key is what a request asks (role and backend identity, the prompt file's digest, the image's content id), never how
it is interpreted (the fitted scores) or how fast it runs; a refit therefore rereads the store and buys nothing."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from curation.profile.config import canonical_bytes
from curation.storage import ShardState, Storage
from curation.storage.keys import shard_id_for
from curation.vlm.stage_answers import ANSWER_SCHEMA, Answer, answer_of, answers_table
from curation.vlm.stage_prompts import LETTERS

from .settings import AestheticConfigError, VlmRef

# protocol-bound: the stage, file and layout names of the answer store; the layout enters every shard hash
STAGE, ANSWERS_FILE, LAYOUT = "aesthetic_vlm", "answers.parquet", "aesthetic_vlm.v1"
# protocol-bound: the scoring modes of a stored answer and the fit forms the answer store can serve (the store keeps the
# letter probabilities or verbal confidences, not the chosen letter, so the `choice` form of the experiment is refused)
MODE_FIRST_TOKEN, MODE_STRUCTURED = "score_first_token", "structured_answer"
FORM_EXPECTED, FORM_CONFIDENCE, FORM_CHOICE = "expected", "confidence", "choice"
FORMS_OF_MODE = {MODE_FIRST_TOKEN: (FORM_EXPECTED,), MODE_STRUCTURED: (FORM_CONFIDENCE,)}
PROMPT_SECTIONS = ("id", "letters", "first_token", "structured")
# protocol-bound: the reasons a score is null (the stage summary and `unscored_reasons` use the same words)
NO_ANSWER, MODE_MISMATCH, UNUSABLE = "no_answer", "answer_mode_differs_from_fit", "answer_not_usable"
_FENCE = "```"
# artifact-bound: the record field of the fitted letter scores that holds `identity_digest(identity_of(...))`
IDENTITY_FIELD = "identity_sha256"


@dataclass(frozen=True, slots=True)
class PromptFile:
    id: str
    letters: tuple[str, ...]
    first_token: str
    structured: str
    sha256: str  # of the file


@dataclass(frozen=True, slots=True)
class ScoreMap:
    """The fitted letter scores (the part 2 experiment artifact, `vlm_fit.write_artifact`), checked against the profile."""

    letters: tuple[str, ...]
    mode: str
    form: str
    scores: tuple[float, ...]
    sha256: str  # of the file


@dataclass(frozen=True, slots=True)
class VlmAssets:
    prompt: PromptFile
    scores: ScoreMap


def prompts_digest(first_token: str, structured: str) -> str:
    """The digest the experiment artifact records as `prompts_sha256` (the two texts, NUL-joined)."""
    return hashlib.sha256("\0".join((first_token, structured)).encode()).hexdigest()


def read_pinned(project_root: Path, relative: str, sha256: str, what: str) -> bytes:
    """The bytes of a project file whose SHA-256 the profile pins: inside the project, a regular file, equal digest."""
    root = project_root.resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise AestheticConfigError(f"{what} {relative!r} resolves outside the project")
    if not path.is_file():
        raise AestheticConfigError(f"{what} {relative!r} is not a file")
    data = path.read_bytes()
    found = hashlib.sha256(data).hexdigest()
    if found != sha256:
        raise AestheticConfigError(f"{what} {relative!r} has SHA-256 {found}, the profile pins {sha256}")
    return data


def parse_prompt(data: bytes, sha256: str) -> PromptFile:
    """`prompts/<id>.md`: a `## name` heading per section, the first fenced block under it is the section's text."""
    lines = data.decode("utf-8").splitlines()
    sections: dict[str, str] = {}
    name: str | None = None
    block: list[str] | None = None
    for line in lines:
        if block is not None:
            if line.strip() == _FENCE:
                if name is not None and name not in sections:
                    sections[name] = "\n".join(block)
                block = None
            else:
                block.append(line)
        elif line.startswith("## "):
            name = line[3:].strip()
        elif line.strip().startswith(_FENCE) and name is not None and name not in sections:
            block = []
    missing = [s for s in PROMPT_SECTIONS if not sections.get(s)]
    if missing:
        raise AestheticConfigError(f"the prompt file has no text under: {', '.join(missing)}")
    letters = tuple(sections["letters"].split())
    if len(letters) < 2 or len(set(letters)) != len(letters):
        raise AestheticConfigError("the prompt file's letters must be at least two distinct names")
    return PromptFile(sections["id"], letters, sections["first_token"], sections["structured"], sha256)


def _scores(data: bytes, sha256: str) -> tuple[dict[str, Any], ScoreMap]:
    import pyarrow as pa

    rows = pq.read_table(pa.BufferReader(data)).to_pylist()
    if len(rows) != 1:
        raise AestheticConfigError("the fitted letter scores must hold exactly one record")
    rec: dict[str, Any] = rows[0]
    scores = rec.get("scores")
    mode, form = rec.get("mode"), rec.get("form")
    if (
        mode not in FORMS_OF_MODE
        or not isinstance(scores, list)
        or not isinstance(rec.get("letters"), list)
        or len(scores) != len(rec["letters"])
        or any(isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v) for v in scores)
        or any(b < a for a, b in zip(scores, scores[1:], strict=False))
    ):
        raise AestheticConfigError("the fitted letter scores are malformed")
    if form not in FORMS_OF_MODE[mode]:
        raise AestheticConfigError(
            f"the fitted letter scores use form {form!r} in mode {mode!r}; the answer store serves "
            f"{', '.join(FORMS_OF_MODE[mode])} only (the chosen letter is not stored: refit with a supported form)"
        )
    return rec, ScoreMap(tuple(rec["letters"]), mode, form, tuple(float(v) for v in scores), sha256)


def load_assets(project_root: Path, ref: VlmRef) -> VlmAssets:
    """Both pinned files, checked against each other and against the profile's role and backend (R-006: a fit never
    transfers to another prompt text, model, provider, letters or image side)."""
    prompt = parse_prompt(
        read_pinned(project_root, ref.prompt_path, ref.prompt_sha256, "aesthetic.vlm.prompt.path"),
        ref.prompt_sha256,
    )
    data = read_pinned(project_root, ref.scores_path, ref.scores_sha256, "aesthetic.vlm.scores.path")
    rec, scores = _scores(data, ref.scores_sha256)
    backend, image = ref.identity["backend"], ref.identity["image"]
    expected = {
        "prompt_id": ref.identity["role"]["prompt_id"],
        "letters": list(prompt.letters),
        "provider": backend["provider"],
        "model_id": backend["model_id"],
        "prompts_sha256": prompts_digest(prompt.first_token, prompt.structured),
        "image_max_side": image["max_side"],
    }
    if prompt.letters != LETTERS:
        raise AestheticConfigError(
            f"the prompt file's letters {list(prompt.letters)} differ from the answer store's {list(LETTERS)}"
        )
    if prompt.id != ref.identity["role"]["prompt_id"]:
        raise AestheticConfigError(
            f"the prompt file is {prompt.id!r}, vlm.roles.{ref.role}.prompt_id is {ref.identity['role']['prompt_id']!r}"
        )
    role_mode = ref.identity["role"]["mode"]
    if role_mode != scores.mode:  # known before any call: the role cannot produce the fitted answer mode
        raise AestheticConfigError(
            f"vlm.roles.{ref.role}.mode is {role_mode!r} but the fitted letter scores were fitted on answer mode "
            f"{scores.mode!r}; set the role to that mode or refit"
        )
    for key, value in expected.items():
        if rec.get(key) != value:
            raise AestheticConfigError(
                f"the fitted letter scores were fitted on another {key} ({rec.get(key)!r}) than this profile "
                f"uses ({value!r}); refit them"
            )
    # everything else that changes what the model sees or how it answers (backend revision, logprobs, extra body,
    # thinking-off wire, role sampling, image resample and pixel cap, ...) is in the identity the fit recorded as a digest
    fitted_identity, wanted = rec.get(IDENTITY_FIELD), identity_digest(ref.identity)
    if fitted_identity != wanted:
        raise AestheticConfigError(
            f"the fitted letter scores were fitted on another {IDENTITY_FIELD} ({fitted_identity!r}) than this "
            f"profile's role, backend and image preparation give ({wanted!r}); a missing value means the artifact "
            f"was fitted before the digest existed, or the fit profile names the role or the backend differently "
            f"(the digest includes the role and backend labels, so a fit profile and a production profile must use "
            f"the same label names); refit it (`python -m experiments.aesthetic fit-vlm` with a new "
            f"artifact path) and pin the new file"
        )
    return VlmAssets(prompt, scores)


def ask_key(ref: VlmRef, content_id: str) -> str:
    """What one request asks, as a digest (see the module text)."""
    body = {
        "layout": LAYOUT,
        "identity": ref.identity,
        "prompt_sha256": ref.prompt_sha256,
        "content_id": content_id,
    }
    return "sha256:" + hashlib.sha256(canonical_bytes(body)).hexdigest()


def identity_digest(identity: Mapping[str, Any]) -> str:
    """The digest of a role identity the fitted letter scores record as `identity_sha256` (canonical JSON)."""
    return hashlib.sha256(canonical_bytes(identity)).hexdigest()


def identity_of(config: Any, role: str, project_root: Path) -> dict[str, Any]:
    """The role, backend and image preparation of the profile, as plain JSON (what an answer means), for a role whose
    mode the answer store can serve. Read through the S7 client's own settings reader, so a refusal there is this key's
    refusal. `project_root` is the project the profile belongs to."""
    body = role_identity(config, role, project_root)
    if body["role"]["mode"] not in FORMS_OF_MODE:
        raise AestheticConfigError(
            f"vlm.roles.{role}.mode is {body['role']['mode']!r}; the aesthetic source needs "
            f"{', '.join(FORMS_OF_MODE)}"
        )
    return body


def role_identity(config: Any, role: str, project_root: Path) -> dict[str, Any]:
    """`identity_of` without the mode check: what the experiment records when it fits letter scores (its role may use
    another mode; the aesthetic source refuses that at load)."""
    from curation.vlm.errors import VlmConfigError
    from curation.vlm.settings import VlmSettings
    from curation.vlm.stage import _plain as plain
    from curation.vlm.stage import backend_identity

    try:
        settings = VlmSettings.from_config(config, project_root, [role])
    except VlmConfigError as exc:
        raise AestheticConfigError(f"aesthetic.vlm.role {role!r}: {exc}") from exc
    r = settings.roles[role]
    body = {
        "role": plain(r),
        "backend": backend_identity(settings.backends[r.backend]),
        "image": {
            "max_side": settings.image_max_side,
            "resample": settings.image_resample,
            "max_pixels": settings.max_image_pixels,
            "source": "original",
        },
    }
    normal: dict[str, Any] = json.loads(canonical_bytes(body))
    return normal


# ---- the answer store -------------------------------------------------------------------------------------------------
def _shard(n: int) -> str:
    return shard_id_for(STAGE, str(n))


def answer_states(store: Storage) -> list[ShardState]:
    """The committed answer shards, in numbering order (the listing S9 binds into its input digest)."""
    states: list[ShardState] = []
    while (state := store.read_state(STAGE, _shard(len(states)))) is not None:
        states.append(state)
    return states


def _file_key(state: ShardState) -> str:
    return next(f.key for f in state.files if f.key.rpartition("/")[2] == ANSWERS_FILE)


def read_answers(store: Storage, states: Sequence[ShardState]) -> dict[str, Answer]:
    """`ask_key` -> first stored answer. A shard written under another layout is never read as this one."""
    out: dict[str, Answer] = {}
    for st in states:
        if st.stage_hash != LAYOUT:
            continue
        for record in store.read_table(st, _file_key(st)).to_pylist():
            a = answer_of({f.name: record[f.name] for f in ANSWER_SCHEMA})
            out.setdefault(a.ask_key, a)
    return out


def put_answers(store: Storage, number: int, wave: Sequence[Answer]) -> None:
    """Commit one wave as shard `number` (state file last, one writer: the stage owns the numbering)."""
    from curation.router.inputs import digest_parts

    digest = digest_parts(LAYOUT, *(a.ask_key for a in wave))
    with store.shard_writer(STAGE, _shard(number), LAYOUT, digest) as w:
        w.write_parquet(ANSWERS_FILE, answers_table(list(wave)))


def digest_parts(scores_sha256: str, states: Sequence[ShardState]) -> list[str]:
    """What the S9 input digest binds when the source is `vlm`: the pinned letter scores and every answer shard read."""
    parts = ["aesthetic_vlm", scores_sha256]
    for st in states:
        parts += [st.shard, st.attempt_id, st.stage_hash, st.input_digest]
        parts += [f"{f.key}\0{f.size}\0{f.sha256}" for f in st.files]
    return parts


# ---- answer -> score --------------------------------------------------------------------------------------------------
def score_answer(scores: ScoreMap, answer: Answer) -> tuple[float | None, str | None]:
    """(score, None) or (None, reason). The score is the fitted letter scores times the stored vector: the first-token
    probabilities (`expected`) or the verbal confidences normalised to sum 1 (`confidence`)."""
    if answer.status != "ok":
        return None, f"{answer.status}:{answer.reason}" if answer.reason else answer.status
    if answer.scoring_mode != scores.mode:
        return None, MODE_MISMATCH
    vector = [answer.p_a, answer.p_b, answer.p_c, answer.p_d]
    if len(scores.letters) != len(vector) or any(v is None or not math.isfinite(v) or v < 0 for v in vector):
        return None, UNUSABLE
    values = [float(v) for v in vector if v is not None]
    if scores.form == FORM_CONFIDENCE:
        total = sum(values)
        if total <= 0:
            return None, UNUSABLE
        values = [v / total for v in values]
    return float(sum(v * s for v, s in zip(values, scores.scores, strict=True))), None


def read_scores(
    store: Storage, ref: VlmRef, assets: VlmAssets, content_ids: Sequence[str]
) -> tuple[dict[str, float], dict[str, str]]:
    """`content_id` -> score for every image with a usable stored answer, and `content_id` -> reason for the others."""
    answers = read_answers(store, answer_states(store))
    scored: dict[str, float] = {}
    why: dict[str, str] = {}
    for cid in content_ids:
        answer = answers.get(ask_key(ref, cid))
        if answer is None:
            why[cid] = NO_ANSWER
            continue
        value, reason = score_answer(assets.scores, answer)
        if value is None:
            why[cid] = reason or UNUSABLE
        else:
            scored[cid] = value
    return scored, why
