"""Cross-field rules and path containment: what one key's schema cannot say.

Each rule reads the typed values (failed leaves are skipped, so a problem elsewhere never hides these) and
reports into the context. The registry `RULES` (id and one-line meaning) is copied into the generated
`profile.v0` schema (`x-cross-field-rules`) and a test keeps the two equal, because JSON Schema cannot express
them and they must still be discoverable from the schema file.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import yaml

from .. import fspath
from . import paths as P
from .adopt import adopt_problems
from .enums import (
    CALIBRATOR_ARTIFACTS,
    CONTEXT_PROMPT_ID,
    CONTEXT_SCHEMA_ID,
    DEDUP_FITTED_PREFIXES,
    EMBEDDING_FITTED_PREFIXES,
    EMBEDDING_TEXT_PAIRS,
    GPU_PROMPTED_ADAPTERS,
    GPU_VECTOR_ADAPTERS,
    ONNX_ADAPTERS,
    SAMPLING_NAMES,
    STORAGE_BACKENDS,
    TEXT_DETECTOR_ADAPTERS,
    VLM_ARTIFACT_KEY,
    VLM_CUT_KEYS,
    VLM_DIGEST_KEY,
)
from .problems import Ctx, ProfileError
from .reads import DEFAULT_ROLE_BACKEND, role_backend_name
from .sentinels import Sentinel
from .spec import INVALID
from .waits import WAIT_KEYS, retry_wait_problem, wait_problem

Rule = Callable[[dict[str, Any], Ctx, Path], None]
RULES: list[tuple[str, str, Rule]] = []


def rule(rule_id: str, description: str) -> Callable[[Rule], Rule]:
    def register(fn: Rule) -> Rule:
        RULES.append((rule_id, description, fn))
        return fn

    return register


def g(values: Any, dotted: str) -> Any:
    """Value at a dotted path, or None when absent, failed or still a sentinel."""
    cur = values
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return None if cur is INVALID or isinstance(cur, Sentinel) else cur


def _err(ctx: Ctx, code: str, path: str, message: str) -> None:
    ctx.error(code, path, ctx.marks.get(path), message)


@rule("source_ids_unique", "input.sources[].id values are unique (they name export folders)")
def _source_ids(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    sources = g(v, "input.sources") or []
    seen: dict[str, int] = {}
    for i, src in enumerate(sources):
        sid = src.get("id") if isinstance(src, dict) else None
        if isinstance(sid, str):
            if sid in seen:
                _err(ctx, "cross", f"input.sources[{i}].id", f"repeats the id of input.sources[{seen[sid]}]")
            seen.setdefault(sid, i)


@rule("pvc_matches_tier", "the pvc block exists exactly when storage.scratch.tier is pvc_rwx")
def _pvc(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    tier = g(v, "storage.scratch.tier")
    if tier is None:
        return
    if tier == "pvc_rwx" and "pvc" not in v:
        _err(
            ctx, "cross", "storage.scratch.tier", "pvc_rwx needs the pvc block (access_mode, mount_path, ...)"
        )
    if tier != "pvc_rwx" and "pvc" in v:
        _err(
            ctx,
            "cross",
            "pvc",
            f"the pvc block is only valid with storage.scratch.tier: pvc_rwx, not {tier!r}",
        )


@rule(
    "roles_bound_to_backends",
    "every vlm.roles.<role>.backend and concepts.tree.role names an existing entry; a role backend absent or null "
    "binds vlm.backends.main, which must then exist (decision 327)",
)
def _roles(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    backends = g(v, "vlm.backends")
    roles = g(v, "vlm.roles")
    if isinstance(backends, dict) and isinstance(roles, dict):
        for name, role in roles.items():
            if not isinstance(role, dict):
                continue
            b = role_backend_name(role)
            if isinstance(b, str) and b not in backends:
                why = (
                    f"absent or null binds vlm.backends.{DEFAULT_ROLE_BACKEND} (decision 327), which is not a key "
                    "of vlm.backends; name a backend or add that one"
                    if role.get("backend") is None
                    else f"{b!r} is not a key of vlm.backends"
                )
                _err(ctx, "cross", f"vlm.roles.{name}.backend", why)
    tree_role = g(v, "concepts.tree.role")
    if isinstance(tree_role, str) and isinstance(roles, dict) and tree_role not in roles:
        _err(ctx, "cross", "concepts.tree.role", f"{tree_role!r} is not a key of vlm.roles")


@rule(
    "context_writer_role",
    "while input.folder_mode.create_context.enabled is true, vlm.roles.context_writer is a generate role that sends "
    f"images, with reasoning off, output json_schema, schema {CONTEXT_SCHEMA_ID} and prompt {CONTEXT_PROMPT_ID} "
    "(decision 326, T-CTXGEN)",
)
def _context_writer(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    if g(v, "input.folder_mode.create_context.enabled") is not True:
        return
    role = g(v, "vlm.roles.context_writer")
    if not isinstance(role, dict):
        return  # the role spec reports a missing or malformed role
    checks: tuple[tuple[str, Any, str], ...] = (
        ("mode", "generate", "the concept text is a generated answer"),
        ("reasoning.mode", "off", "thinking stays off for every VLM role (R-006)"),
        ("output.format", "json_schema", "the answer is checked against its schema"),
        ("output.schema_id", CONTEXT_SCHEMA_ID, "the one answer schema the step implements"),
        ("prompt_id", CONTEXT_PROMPT_ID, "the one prompt the step implements"),
    )
    for key, wanted, why in checks:
        value = g(v, f"vlm.roles.context_writer.{key}")
        if isinstance(value, Sentinel) or value == wanted:
            continue  # a sentinel is refused by the run mode that reads it
        _err(ctx, "cross", f"vlm.roles.context_writer.{key}", f"must be {wanted!r} ({why}), got {value!r}")
    if "image" in role and role.get("image") is None:
        _err(
            ctx,
            "cross",
            "vlm.roles.context_writer.image",
            "the concept text is written from the folder's images: the role must send images, not null",
        )


@rule(
    "context_precedence_folder_name_last",
    "while input.folder_mode.create_context.enabled is true, folder_name is the last entry of "
    "input.folder_mode.precedence: the step writes texts only for folders with no text file and no CSV row, and it "
    "finds them as the folders discovery names after their folder (T-CTXGEN fix round 1)",
)
def _context_precedence(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    if g(v, "input.folder_mode.create_context.enabled") is not True:
        return
    order = g(v, "input.folder_mode.precedence")
    if isinstance(order, list) and order and order[-1] != "folder_name":
        _err(
            ctx,
            "cross",
            "input.folder_mode.precedence",
            f"must end with 'folder_name' while create_context.enabled is true (a folder with a text file or a "
            f"CSV row would otherwise get a generated text), got {order!r}",
        )


@rule(
    "context_in_place_on_paths",
    "input.folder_mode.create_context.output in_place (with enabled true) needs every folder-mode source root and "
    "info_root to be a filesystem path: an object store has no exclusive create, so a file could be overwritten "
    "(decision 326)",
)
def _context_in_place(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    cc = g(v, "input.folder_mode.create_context")
    if not isinstance(cc, dict) or cc.get("enabled") is not True or cc.get("output") != "in_place":
        return
    sources = g(v, "input.sources")
    for i, src in enumerate(sources if isinstance(sources, list) else []):
        if not isinstance(src, dict) or src.get("mode") != "folder":
            continue
        for key in ("root", "info_root"):
            text = src.get(key)
            if isinstance(text, str) and P.uri_parts(text) is not None:
                _err(
                    ctx,
                    "cross",
                    f"input.sources[{i}].{key}",
                    "is an object-store URI; create_context.output in_place writes only into a filesystem tree "
                    "(use output: export)",
                )


@rule(
    "budget_matches_backends", "vlm.budget_calls has exactly one entry per vlm.backends entry (decision 88)"
)
def _budget(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    backends, budget = g(v, "vlm.backends"), g(v, "vlm.budget_calls")
    if isinstance(backends, dict) and isinstance(budget, dict):
        for name in backends:
            if name not in budget:
                _err(ctx, "cross", "vlm.budget_calls", f"no budget for backend {name!r}")
        for name in budget:
            if name not in backends:
                _err(ctx, "cross", f"vlm.budget_calls.{name}", f"{name!r} is not a key of vlm.backends")


@rule(
    "provider_fields",
    "openai_compatible backends need base_urls and a dialect; cloud providers need api_key_file and no dialect; thinking_off_wire is required for anthropic, gemini and the openai_generic dialect and null for llama_server and vllm (decision 59, T-012a); an anthropic backend has logprobs unsupported and logprobs probe needs capability_probe true (T-LOGPROBFB)",
)
def _providers(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    backends = g(v, "vlm.backends")
    if not isinstance(backends, dict):
        return
    for name, b in backends.items():
        if not isinstance(b, dict):
            continue
        provider = b.get("provider")
        if provider == "openai_compatible" and "base_urls" not in b:
            _err(ctx, "cross", f"vlm.backends.{name}", "an openai_compatible backend needs base_urls")
        if provider in ("anthropic", "gemini") and b.get("api_key_file") is None:
            _err(
                ctx,
                "cross",
                f"vlm.backends.{name}.api_key_file",
                f"the {provider} provider needs a key file under .secrets/",
            )
        dialect = b.get("dialect")
        if provider == "openai_compatible" and dialect is None:
            _err(
                ctx,
                "cross",
                f"vlm.backends.{name}.dialect",
                "an openai_compatible backend names its request dialect (llama_server, vllm or openai_generic)",
            )
        if provider in ("anthropic", "gemini") and dialect is not None:
            _err(
                ctx,
                "cross",
                f"vlm.backends.{name}.dialect",
                f"the {provider} provider has no dialect: use null",
            )
        # T-012a fix rounds 1 and 2: where the off switch depends on the model (anthropic, gemini, the openai_generic
        # dialect) the profile gives the body fragment; the template dialects (llama_server, vllm) have one documented
        # switch (`reasoning.template_kwargs_key`) and must say null. A sentinel dialect decides nothing here.
        wire = b.get("thinking_off_wire")
        needs = provider in ("anthropic", "gemini") or (
            provider == "openai_compatible" and dialect == "openai_generic"
        )
        refuses = provider == "openai_compatible" and dialect in ("llama_server", "vllm")
        if needs and wire is None:
            _err(
                ctx,
                "cross",
                f"vlm.backends.{name}.thinking_off_wire",
                f"the {dialect or provider} backend needs the request-body fragment that turns thinking off for its model",
            )
        if refuses and wire is not None:
            _err(
                ctx,
                "cross",
                f"vlm.backends.{name}.thinking_off_wire",
                f"the {dialect} dialect switches thinking through reasoning.template_kwargs_key: use null",
            )
        # T-LOGPROBFB: whether the model returns token logprobs is a profile fact; the Messages API has no logprobs
        # field (N127) and `probe` is the one value that needs the stored capability record
        logprobs = b.get("logprobs")
        if provider == "anthropic" and logprobs in ("supported", "probe"):
            _err(
                ctx,
                "cross",
                f"vlm.backends.{name}.logprobs",
                "the anthropic provider has no token logprobs (N127): use unsupported",
            )
        if logprobs == "probe" and b.get("capability_probe") is False:
            _err(
                ctx,
                "cross",
                f"vlm.backends.{name}.logprobs",
                "probe needs capability_probe true: the probe is where the finding is made and stored",
            )


@rule(
    "role_sampling_allowed",
    "a role sets only the sampling.* keys that its backend lists in vlm.backends.<name>.sampling_fields; null (and an empty stop) leaves a key out (T-ANTHFIX)",
)
def _role_sampling(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    roles, backends = g(v, "vlm.roles"), g(v, "vlm.backends")
    if not isinstance(roles, dict) or not isinstance(backends, dict):
        return
    for role_name, role in roles.items():
        if not isinstance(role, dict) or not isinstance(role.get("sampling"), dict):
            continue
        name = role_backend_name(role)  # a non-text name is another check's finding
        backend = backends.get(name) if isinstance(name, str) else None
        allowed = backend.get("sampling_fields") if isinstance(backend, dict) else None
        if not isinstance(allowed, list):
            continue  # an unknown backend or a failed list is reported by its own check
        for key in SAMPLING_NAMES:
            value = g(v, f"vlm.roles.{role_name}.sampling.{key}")
            if value is None or value == [] or key in allowed:
                continue
            _err(
                ctx,
                "cross",
                f"vlm.roles.{role_name}.sampling.{key}",
                f"backend {name!r} does not take {key} (vlm.backends.{name}.sampling_fields "
                f"lists {allowed}): set it to null",
            )


@rule(
    "generate_role_logprobs",
    "a generate role sets logprobs.enabled only when its backend's logprobs is not unsupported: the model would reject the field (T-LOGPROBFB)",
)
def _generate_role_logprobs(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    roles, backends = g(v, "vlm.roles"), g(v, "vlm.backends")
    if not isinstance(roles, dict) or not isinstance(backends, dict):
        return
    for role_name, role in roles.items():
        if not isinstance(role, dict) or role.get("mode") != "generate":
            continue
        logprobs = role.get("logprobs")
        name = role_backend_name(role)
        backend = backends.get(name) if isinstance(name, str) else None
        if (
            isinstance(logprobs, dict)
            and logprobs.get("enabled") is True
            and isinstance(backend, dict)
            and backend.get("logprobs") == "unsupported"
        ):
            _err(
                ctx,
                "cross",
                f"vlm.roles.{role_name}.logprobs.enabled",
                f"backend {name!r} says vlm.backends.{name}.logprobs is unsupported, so a generate role cannot ask "
                "for logprobs: set it to false",
            )


@rule(
    "keyword_judges_independent",
    "review.keyword_judge.min_judges does not exceed the number of distinct families among the models of review.agents.providers "
    "(family = ground_truth.silver.families.<model>, else the model itself with a warning in the modes that compare judges: decision 235): "
    "two agent names on one model are one judge (decision 184)",
)
def _keyword_judges(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    need = g(v, "review.keyword_judge.min_judges")
    providers = g(v, "review.agents.providers")
    families = g(v, "ground_truth.silver.families")
    if isinstance(need, bool) or not isinstance(need, int) or not isinstance(providers, dict):
        return
    mapping = families if isinstance(families, dict) else {}
    models = {
        p.get("model") for p in providers.values() if isinstance(p, dict) and isinstance(p.get("model"), str)
    }
    distinct = {mapping[m] if isinstance(mapping.get(m), str) else m for m in models}
    if need > len(distinct):
        _err(
            ctx,
            "cross",
            "review.keyword_judge.min_judges",
            f"{need} judges of different families are required but review.agents.providers has models of {len(distinct)} "
            f"family(ies): judges of one family are one judge (ground_truth.silver.families maps model ids to families)",
        )


@rule("chosen_in_candidates", "embedding.main_model.chosen is one of embedding.main_model.candidates")
def _chosen(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    chosen, cands = g(v, "embedding.main_model.chosen"), g(v, "embedding.main_model.candidates")
    if isinstance(chosen, str) and isinstance(cands, list) and chosen not in cands:
        _err(ctx, "cross", "embedding.main_model.chosen", f"{chosen!r} is not in candidates")


@rule(
    "models_in_registry",
    "embedding.main_model.chosen, embedding.copy_descriptor.model and every gpu_pass.heads.*.model name a key of models",
)
def _registry(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    registry = g(v, "models")
    if not isinstance(registry, dict):
        return
    refs = [
        "embedding.main_model.chosen",
        "embedding.copy_descriptor.model",
        *(
            f"gpu_pass.heads.{h}.model"
            for h in ("iqa", "nsfw_level", "watermark_p", "text_area_ratio", "nudenet")
        ),
    ]
    for ref in refs:
        value = g(v, ref)
        if isinstance(value, str) and value not in registry:
            _err(ctx, "cross", ref, f"{value!r} is not a key of models")


@rule(
    "main_text_pair",
    "the adapter of models.<embedding.main_model.chosen> is a main-embedding adapter (a key of enums.EMBEDDING_TEXT_PAIRS) and models.<concepts.text_model> has its text twin (T-020b: a model switch that forgets the text side fails at load, not after the S2 pass)",
)
def _main_text_pair(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    registry = g(v, "models")
    chosen, text = g(v, "embedding.main_model.chosen"), g(v, "concepts.text_model")
    if not isinstance(registry, dict) or not isinstance(chosen, str) or chosen not in registry:
        return  # absent, a sentinel, or not a key: `models_in_registry` and the schema report it
    main = registry[chosen]
    adapter = main.get("adapter") if isinstance(main, dict) else None
    if not isinstance(adapter, str):
        return
    if adapter not in EMBEDDING_TEXT_PAIRS:
        _err(
            ctx,
            "cross",
            "embedding.main_model.chosen",
            f"models.{chosen}.adapter is {adapter!r}, not a main-embedding adapter "
            f"(one of {sorted(EMBEDDING_TEXT_PAIRS)})",
        )
        return
    if not isinstance(text, str):
        return
    if text not in registry:
        _err(ctx, "cross", "concepts.text_model", f"{text!r} is not a key of models")
        return
    entry = registry[text]
    got = entry.get("adapter") if isinstance(entry, dict) else None
    wanted = EMBEDDING_TEXT_PAIRS[adapter]
    if isinstance(got, str) and got != wanted:
        _err(
            ctx,
            "cross",
            "concepts.text_model",
            f"models.{text}.adapter is {got!r}, but the main model {chosen!r} ({adapter}) needs its text twin "
            f"{wanted!r}: switch concepts.text_model together with embedding.main_model.chosen",
        )


@rule(
    "bakeoff_options_apply",
    "embedding.bakeoff.primary.siblings is exclude only with primary.level keyword; embedding.bakeoff.verdict_on is unpinned only with a ground_truth.split.pinned file (T-020b: no option is accepted where it would be ignored)",
)
def _bakeoff_options(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    siblings, level = g(v, "embedding.bakeoff.primary.siblings"), g(v, "embedding.bakeoff.primary.level")
    if siblings == "exclude" and isinstance(level, str) and level != "keyword":
        _err(
            ctx,
            "cross",
            "embedding.bakeoff.primary.siblings",
            f"exclude applies to the keyword level only; primary.level is {level!r}",
        )
    scope = g(v, "embedding.bakeoff.verdict_on")
    gt_split = g(v, "ground_truth.split")
    if scope == "unpinned" and isinstance(gt_split, dict) and g(v, "ground_truth.split.pinned") is None:
        _err(
            ctx,
            "cross",
            "embedding.bakeoff.verdict_on",
            "unpinned needs ground_truth.split.pinned (the folders of the earlier run); it is null",
        )


@rule("metric_only_for_pyiqa", "models.<id>.metric is present exactly for the adapter pyiqa_metric")
def _metric(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    registry = g(v, "models")
    if not isinstance(registry, dict):
        return
    for name, entry in registry.items():
        if not isinstance(entry, dict):
            continue
        adapter, has = entry.get("adapter"), "metric" in entry
        if adapter == "pyiqa_metric" and not has:
            _err(ctx, "cross", f"models.{name}.metric", "the adapter pyiqa_metric needs the key metric")
        if adapter != "pyiqa_metric" and has and isinstance(adapter, str):
            _err(ctx, "cross", f"models.{name}.metric", f"the adapter {adapter} takes no metric")


@rule(
    "pyiqa_input_unnormalised",
    "models.<id>.input.mean and .std are null for the adapter pyiqa_metric (the metric normalises inside, input in [0, 1])",
)
def _pyiqa_input(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    registry = g(v, "models")
    if not isinstance(registry, dict):
        return
    for name, entry in registry.items():
        if not isinstance(entry, dict) or entry.get("adapter") != "pyiqa_metric":
            continue
        block = entry.get("input")
        for key in ("mean", "std"):
            if isinstance(block, dict) and g(block, key) is not None:
                _err(ctx, "cross", f"models.{name}.input.{key}", "must be null for the adapter pyiqa_metric")


@rule(
    "download_token_needs_https",
    "model_store.download.token_key_file needs an https hub_endpoint (a loopback http endpoint is allowed): the token never travels in clear text",
)
def _token_needs_https(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    token, endpoint = g(v, "model_store.download.token_key_file"), g(v, "model_store.download.hub_endpoint")
    if isinstance(token, str) and isinstance(endpoint, str) and not P.secret_may_travel(endpoint):
        _err(
            ctx,
            "cross",
            "model_store.download.token_key_file",
            f"a token file is set but hub_endpoint {endpoint!r} is not https (or a loopback host)",
        )


@rule(
    "download_claim_waits",
    "model_store.download.claim.wait_timeout_s exceeds claim.stale_s + claim.poll_s (else a dead owner's claim could never be taken over)",
)
def _claim_waits(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    stale, poll = g(v, "model_store.download.claim.stale_s"), g(v, "model_store.download.claim.poll_s")
    wait = g(v, "model_store.download.claim.wait_timeout_s")
    numbers = (stale, poll, wait)
    if all(isinstance(n, int | float) and not isinstance(n, bool) for n in numbers) and wait <= stale + poll:
        _err(
            ctx,
            "cross",
            "model_store.download.claim.wait_timeout_s",
            f"{wait:g} must exceed claim.stale_s + claim.poll_s ({stale + poll:g})",
        )


@rule(
    "wait_limits",
    "every time-valued key that reaches a platform wait (sleep, event wait, join, subprocess wait, timer, socket timeout) is a duration this platform can wait, and so is the longest wait of a retry chain (waits.WAIT_KEYS lists every key)",
)
def _wait_limits(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    for key in WAIT_KEYS:
        if key.check not in ("wait", "process", "socket", "chain"):
            continue
        names = list(g(v, key.path.partition(".<n>")[0]) or {}) if "<n>" in key.path else [""]
        for name in names:
            path = key.path.replace("<n>", name)
            value = g(v, path)
            if not isinstance(value, int | float) or isinstance(value, bool):
                continue  # absent, failed or a sentinel: the schema (or the sentinel gate) reports it
            if key.check == "chain":
                retries = g(v, key.retries)
                if not isinstance(retries, int) or isinstance(retries, bool):
                    continue
                problem = retry_wait_problem(value, retries)
            else:
                problem = wait_problem(
                    value,
                    socket_factor=key.factor if key.check == "socket" else 0.0,
                    process=key.check == "process",
                    # a lock wait keeps `TIMEOUT_MAX`; a `time.sleep` has its own limit (N139)
                    sleep=key.primitive == "sleep",
                )
            if problem is not None:
                _err(ctx, "cross", path, problem)


@rule(
    "output_dim_for_embeddings",
    "models.<id>.output_dim is present exactly for the adapters that write a vector (enums.GPU_VECTOR_ADAPTERS)",
)
def _output_dim(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    registry = g(v, "models")
    if not isinstance(registry, dict):
        return
    for name, entry in registry.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("adapter"), str):
            continue
        vector, has = (
            entry["adapter"] in GPU_VECTOR_ADAPTERS,
            "output_dim" in entry,
        )
        if vector and not has:
            _err(
                ctx, "cross", f"models.{name}.output_dim", f"the adapter {entry['adapter']} needs output_dim"
            )
        if not vector and has:
            _err(
                ctx, "cross", f"models.{name}.output_dim", f"the adapter {entry['adapter']} writes no vector"
            )


@rule(
    "prompted_input_keys",
    "models.<id>.input.max_pixels and .system_prompt are present exactly for the adapters that run a Qwen-style processor (enums.GPU_PROMPTED_ADAPTERS)",
)
def _prompted_input(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    registry = g(v, "models")
    if not isinstance(registry, dict):
        return
    for name, entry in registry.items():
        inp = entry.get("input") if isinstance(entry, dict) else None
        if not isinstance(inp, dict) or not isinstance(entry.get("adapter"), str):
            continue
        needs = entry["adapter"] in GPU_PROMPTED_ADAPTERS
        for key in ("max_pixels", "system_prompt"):
            if needs and inp.get(key) is None:
                _err(ctx, "cross", f"models.{name}.input.{key}", f"the adapter {entry['adapter']} needs it")
            if not needs and key in inp:
                _err(
                    ctx,
                    "cross",
                    f"models.{name}.input.{key}",
                    f"the adapter {entry['adapter']} takes no {key}",
                )


@rule("mistral_input_keys", "Mistral vision preprocessing keys are required only for its image adapter")
def _mistral_input(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    registry = g(v, "models")
    if not isinstance(registry, dict):
        return
    for name, entry in registry.items():
        inp = entry.get("input") if isinstance(entry, dict) else None
        if not isinstance(inp, dict) or not isinstance(entry.get("adapter"), str):
            continue
        needs = entry["adapter"] == "mistral_embedding_vision"
        if entry["adapter"] in ("mistral_embedding_vision", "mistral_embedding_text"):
            for key, expected in (("resize", "none"), ("mean", None), ("std", None)):
                if inp.get(key) != expected:
                    _err(ctx, "cross", f"models.{name}.input.{key}", f"Mistral needs {expected!r}")
            for key in ("platform", "licence"):
                if not entry.get(key):
                    _err(ctx, "cross", f"models.{name}.{key}", f"the adapter {entry['adapter']} needs it")
        for key in ("mistral_transform", "mistral_size"):
            if needs and inp.get(key) is None:
                _err(ctx, "cross", f"models.{name}.input.{key}", f"the adapter {entry['adapter']} needs it")
            if not needs and key in inp:
                _err(
                    ctx,
                    "cross",
                    f"models.{name}.input.{key}",
                    f"the adapter {entry['adapter']} takes no {key}",
                )
        resample = inp.get("resample")
        if needs and resample not in ("CV2_AREA", "BICUBIC"):
            _err(ctx, "cross", f"models.{name}.input.resample", "Mistral vision needs CV2_AREA or BICUBIC")
        if entry["adapter"] == "mistral_embedding_text" and resample is not None:
            _err(ctx, "cross", f"models.{name}.input.resample", "Mistral text needs null")
        if entry["adapter"] != "mistral_embedding_text" and not needs and resample is None:
            _err(ctx, "cross", f"models.{name}.input.resample", "the adapter needs a resampler")


@rule("router_bands", "router.absent_p_max is below router.present_p_min (the bands must not overlap)")
def _bands(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    lo, hi = g(v, "router.absent_p_max"), g(v, "router.present_p_min")
    if isinstance(lo, float) and isinstance(hi, float) and lo >= hi:
        _err(ctx, "cross", "router.absent_p_max", f"{lo} is not below router.present_p_min ({hi})")


@rule(
    "fit_operating_points",
    "each key of fit.operating_points names a key of this profile that a fit result declares eligible (today the folder-health keys), holds a value (not a sentinel) and is listed once: an operating point is a value the user chose (decision 245), so it cannot be a placeholder, and a fitted key is never typed (R-004)",
)
def _operating_points(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    fit = v.get("fit")
    points = fit.get("operating_points") if isinstance(fit, dict) else None
    if not isinstance(points, list):
        return
    # deferred: the declaration lives with the fit result (`fit.health`), and the fit package reads this one
    from curation.fit.operating import ineligible_reason

    seen: set[str] = set()
    for i, entry in enumerate(points):
        keys = entry.get("keys") if isinstance(entry, dict) else None
        for key in keys if isinstance(keys, list) else []:
            if not isinstance(key, str):
                continue
            where = f"fit.operating_points[{i}].keys"
            if key in seen:
                _err(ctx, "cross", where, f"{key!r} is listed twice")
            seen.add(key)
            problem = _fitted_key_problem(v, key)
            if problem is not None:
                _err(ctx, "cross", where, f"{key!r} {problem.replace('a fitted key', 'an operating point')}")
                continue
            reason = ineligible_reason(key)
            if reason is not None:
                _err(ctx, "cross", where, reason)


@rule(
    "keyword_accept_needs_present_accept",
    "router.keyword_auto_accept is true only with router.present_auto_accept true (a keyword is not kept by score alone while the composite is verified, decision 210)",
)
def _keyword_accept(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    keyword, present = g(v, "router.keyword_auto_accept"), g(v, "router.present_auto_accept")
    if keyword is True and present is False:
        _err(
            ctx,
            "cross",
            "router.keyword_auto_accept",
            "true while router.present_auto_accept is false: a keyword would be kept by score alone while the composite is verified",
        )


@rule(
    "vlm_decision_bands",
    "decision.vlm_absent_p_max is below decision.vlm_present_p_min (the VLM's absent and present bands must not overlap)",
)
def _vlm_bands(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    lo, hi = g(v, "decision.vlm_absent_p_max"), g(v, "decision.vlm_present_p_min")
    if isinstance(lo, int | float) and isinstance(hi, int | float) and lo >= hi:
        _err(
            ctx, "cross", "decision.vlm_absent_p_max", f"{lo} is not below decision.vlm_present_p_min ({hi})"
        )


@rule(
    "vlm_candidate_bands",
    "decision.vlm_candidate_absent_p_max is below decision.vlm_candidate_present_p_min when both are fitted (the candidate kind's bands must not overlap)",
)
def _vlm_candidate_bands(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    lo, hi = g(v, "decision.vlm_candidate_absent_p_max"), g(v, "decision.vlm_candidate_present_p_min")
    if isinstance(lo, int | float) and isinstance(hi, int | float) and lo >= hi:
        _err(
            ctx,
            "cross",
            "decision.vlm_candidate_absent_p_max",
            f"{lo} is not below decision.vlm_candidate_present_p_min ({hi})",
        )


@rule(
    "probe_decision_bands",
    "for each health class (healthy, unhealthy), decision.probe.doubt_p_max.<class> is below "
    "decision.probe.confirm_p_min.<class> when both are fitted (one probability cannot both flag and confirm an image)",
)
def _probe_decision_bands(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    for health in ("healthy", "unhealthy"):
        lo = g(v, f"decision.probe.doubt_p_max.{health}")
        hi = g(v, f"decision.probe.confirm_p_min.{health}")
        if (
            not isinstance(lo, bool)
            and not isinstance(hi, bool)
            and isinstance(lo, int | float)
            and isinstance(hi, int | float)
            and not lo < hi
        ):
            _err(
                ctx,
                "cross",
                f"decision.probe.doubt_p_max.{health}",
                f"{lo} is not below decision.probe.confirm_p_min.{health} ({hi}): "
                "one probability cannot both flag and confirm an image",
            )


@rule(
    "hamming_within_bits",
    "dedup.near_dup hamming values do not exceed features.phash_bits; dedup.possible_dup_band stays below it",
)
def _hamming(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    bits = g(v, "features.phash_bits")
    if not isinstance(bits, int):
        return
    for key in (
        "dedup.near_dup.phash_hamming_max",
        "dedup.near_dup.start.phash_hamming_max",
        "dedup.possible_dup_band.phash_hamming_max",
    ):
        val = g(v, key)
        if isinstance(val, int) and val > bits:
            _err(ctx, "cross", key, f"{val} exceeds features.phash_bits ({bits})")
    band = g(v, "dedup.possible_dup_band.phash_hamming_max")
    if (
        isinstance(band, int) and band == bits
    ):  # every possible edge is within the width: the hash bound is vacuous
        _err(
            ctx,
            "cross",
            "dedup.possible_dup_band.phash_hamming_max",
            f"{band} equals features.phash_bits ({bits}): every possible edge would be inside the band",
        )


@rule(
    "dedup_envelope",
    "dedup.near_dup thresholds lie inside the search envelope dedup.near_dup.start (a pair outside it is never searched)",
)
def _envelope(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    ham, ham0 = g(v, "dedup.near_dup.phash_hamming_max"), g(v, "dedup.near_dup.start.phash_hamming_max")
    if isinstance(ham, int) and isinstance(ham0, int) and ham > ham0:
        _err(ctx, "cross", "dedup.near_dup.phash_hamming_max", f"{ham} is above the search envelope ({ham0})")
    cos, cos0 = g(v, "dedup.near_dup.sscd_cosine_min"), g(v, "dedup.near_dup.start.sscd_cosine_min")
    if isinstance(cos, (int, float)) and isinstance(cos0, (int, float)) and cos < cos0:
        _err(ctx, "cross", "dedup.near_dup.sscd_cosine_min", f"{cos} is below the search envelope ({cos0})")


@rule(
    "possible_dup_band_bounds",
    "dedup.possible_dup_band lies inside the search envelope dedup.near_dup.start and is looser than dedup.near_dup on both signals",
)
def _band(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    ham, cos = (
        g(v, "dedup.possible_dup_band.phash_hamming_max"),
        g(v, "dedup.possible_dup_band.sscd_cosine_min"),
    )
    ham0, cos0 = g(v, "dedup.near_dup.start.phash_hamming_max"), g(v, "dedup.near_dup.start.sscd_cosine_min")
    ham_n, cos_n = g(v, "dedup.near_dup.phash_hamming_max"), g(v, "dedup.near_dup.sscd_cosine_min")
    key = "dedup.possible_dup_band"
    if isinstance(ham, int) and isinstance(ham0, int) and ham > ham0:
        _err(ctx, "cross", f"{key}.phash_hamming_max", f"{ham} is above the search envelope ({ham0})")
    if isinstance(cos, (int, float)) and isinstance(cos0, (int, float)) and cos < cos0:
        _err(ctx, "cross", f"{key}.sscd_cosine_min", f"{cos} is below the search envelope ({cos0})")
    if isinstance(ham, int) and isinstance(ham_n, int) and ham < ham_n:
        _err(ctx, "cross", f"{key}.phash_hamming_max", f"{ham} is tighter than dedup.near_dup ({ham_n})")
    if isinstance(cos, (int, float)) and isinstance(cos_n, (int, float)) and cos > cos_n:
        _err(ctx, "cross", f"{key}.sscd_cosine_min", f"{cos} is tighter than dedup.near_dup ({cos_n})")


@rule(
    "crop_copies_band_bounds",
    "dedup.crop_copies.band.sscd_cosine_min lies inside the search envelope dedup.near_dup.start and is not tighter than dedup.near_dup",
)
def _crop_band(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    cos = g(v, "dedup.crop_copies.band.sscd_cosine_min")
    cos0, cos_n = g(v, "dedup.near_dup.start.sscd_cosine_min"), g(v, "dedup.near_dup.sscd_cosine_min")
    key = "dedup.crop_copies.band.sscd_cosine_min"
    if isinstance(cos, (int, float)) and isinstance(cos0, (int, float)) and cos < cos0:
        _err(ctx, "cross", key, f"{cos} is below the search envelope ({cos0})")
    if isinstance(cos, (int, float)) and isinstance(cos_n, (int, float)) and cos > cos_n:
        _err(ctx, "cross", key, f"{cos} is tighter than dedup.near_dup.sscd_cosine_min ({cos_n})")


# protocol-bound: the machine-readable record the fit mode writes beside its evidence report (src/curation/fit/evidence.py)
FIT_RECORD = "fit_result.json"
PROBE_FIT_RECORD = "probe_fit.json"
# protocol-bound: a bounded parser limit for that record (it holds a few dozen values and counts)
FIT_RECORD_MAX_BYTES = 4 * 1024 * 1024
# protocol-bound: splits the dev-fitted file into its hand-written header and the region the fit mode writes
# (the one definition: `curation.fit.overlay.MARKER` is this value)
FIT_OVERLAY_MARKER = "# --- below this line: written by `python -m curation.fit` ---"


def _value_at(v: dict[str, Any], dotted: str) -> tuple[bool, Any]:
    def find(node: Any, remaining: str) -> list[Any]:
        if not remaining:
            return [node]
        matches: list[Any] = []
        if isinstance(node, Mapping):
            for key, value in node.items():
                if not isinstance(key, str) or not remaining.startswith(key):
                    continue
                tail = remaining[len(key) :]
                if tail and not tail.startswith((".", "[")):
                    continue
                matches.extend(find(value, tail[1:] if tail.startswith(".") else tail))
                if len(matches) > 1:
                    break
        elif isinstance(node, list) and remaining.startswith("["):
            end = remaining.find("]")
            index = remaining[1:end] if end > 1 else ""
            if (
                index.isascii()
                and index.isdecimal()
                and len(index) <= len(str(len(node)))
                and int(index) < len(node)
            ):
                tail = remaining[end + 1 :]
                if not tail or tail.startswith((".", "[")):
                    matches.extend(find(node[int(index)], tail[1:] if tail.startswith(".") else tail))
        return matches

    found = find(v, dotted)
    return (True, found[0]) if len(found) == 1 else (False, None)


def record_value_problems(
    values: Mapping[str, Any],
    found: Mapping[str, Any],
    keys: Sequence[Any],
    all_keys: Sequence[Any] | None = None,
    inherited: Mapping[str, Any] | None = None,
) -> list[str]:
    """Pure (T-REFITFIX): the value problems of one fit record against a profile. `values` is what the record adopted,
    `found` the profile's value for each of those keys that exists in it, `keys` the keys bound to this record and `all_keys`
    every key of the block (None: the block has no `records`). A bound key must be one the record adopted and equal in the
    profile; a value the record adopted that still stands unchanged and is listed nowhere is refused ("fitted but not listed"),
    except when `inherited` (the values the parent files of the file holding `fitted` give each key) holds that same value: a
    key with a concrete default (an artifact file name) that falls back to it on release equals the old record without having
    been fitted and dropped from the list. A key whose inherited value is a sentinel, differs, or is absent is checked, so a
    fitted value that differs from the default cannot be dropped by hand. `None` checks every key (a caller with no
    provenance keeps the strict rule)."""
    problems: list[str] = []

    def checked(key: str) -> bool:
        return inherited is None or key not in inherited or inherited[key] != values[key]

    for key, expected in values.items():
        equal = key in found and found[key] == expected
        if all_keys is None or key in keys:
            if not equal:
                problems.append(
                    f"{key!r} is {found.get(key)!r} in this profile but the fit record adopted {expected!r}"
                )
            elif key not in keys and checked(key):
                problems.append(f"{key!r} was fitted but is not listed in fitted.keys")
        elif equal and key not in all_keys and checked(key):
            problems.append(f"{key!r} was fitted but is not listed in fitted.keys")
    for i, key in enumerate(keys):
        if isinstance(key, str) and key not in values:
            problems.append(f"fitted.keys[{i}] {key!r} is not a value the fit record adopted")
    return problems


def _strict_production_record(raw: str) -> Any:
    """Bound nesting and reject ambiguous JSON in production evidence records."""
    depth = 0
    in_string = False
    escaped = False
    for char in raw:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > 64:  # protocol-bound: evidence JSON parser nesting limit
                raise ValueError("production fit record exceeds JSON nesting limit")
        elif char in "]}":
            depth -= 1

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"duplicate key {key!r} in production fit record")
            result[key] = value
        return result

    def constant(value: str) -> Any:
        raise ValueError(f"non-finite value {value!r} in production fit record")

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)


def _fitted_record_problems(
    v: dict[str, Any],
    origin: Any,
    keys: list[Any],
    record_file: Path,
    all_keys: list[Any] | None = None,
    inherited: Mapping[str, Any] | None = None,
    adopted_only: bool = False,
    report_file: Path | None = None,
    require_profile_binding: bool = False,
    *,
    is_probe: bool = False,
) -> list[str]:
    """The record of a fit run against this profile: same origin, and every value it adopted is in the profile
    unchanged and listed in `fitted.keys` (so a hand-edited value, a relabelled origin or a key dropped from the list
    is refused). With `all_keys` (the block has `records`, T-FITMERGE) `keys` are the keys bound to this record: each
    must be one it adopted, equal in the profile; a value it adopted that the profile has since replaced or removed
    (another record is bound to it, or a later run released it) is not a problem, but one that still stands unchanged
    and is listed nowhere is. Returns the problems, empty when they agree."""
    try:
        if record_file.stat().st_size > FIT_RECORD_MAX_BYTES:
            return [f"the fit record {record_file.name!r} is larger than {FIT_RECORD_MAX_BYTES} bytes"]
        raw = record_file.read_text(encoding="utf-8")
        record = _strict_production_record(raw) if (origin == "production" or is_probe) else json.loads(raw)
    except FileNotFoundError:
        return [f"the fit record {record_file.name!r} beside the evidence report does not exist (R-004)"]
    except (OSError, ValueError, RecursionError) as exc:
        return [f"the fit record {record_file.name!r} cannot be read: {exc}"]
    values = record.get("values") if isinstance(record, dict) else None
    if not isinstance(values, dict) or not isinstance(record.get("origin"), str):
        return [f"the fit record {record_file.name!r} has no `origin` and `values`"]
    problems: list[str] = []
    if is_probe:
        from curation.fit.probe import verify_probe_fit_record

        problems.extend(verify_probe_fit_record(record, filename=record_file.name))
    if record["origin"] != origin:
        problems.append(f"fitted.origin is {origin!r} but the fit record says {record['origin']!r}")
    present: dict[str, Any] = {}
    for key in values:
        exists, got = _value_at(v, key)
        if exists:
            present[key] = got
    problems.extend(record_value_problems(values, present, keys, all_keys, inherited))
    if origin == "dev" and adopted_only and is_probe:
        problems.append(
            "probe fit records carry dev 4-column labels without gold provenance and cannot satisfy `production_use`"
        )
    elif origin == "dev" and adopted_only:
        info = record.get("info")
        fingerprints = info.get("gold_fingerprints") if isinstance(info, dict) else None
        fit_hash = record.get("config_hash")
        try:
            if report_file is None:
                raise OSError("report path is missing")
            report_lines = report_file.read_text(encoding="utf-8").splitlines()
            profile_line = next((line for line in report_lines if line.startswith("- Profile hash: ")), "")
            gold_line = next(
                (line for line in report_lines if line.startswith("- Gold fingerprint(s): ")), ""
            )
            if (
                not isinstance(fit_hash, str)
                or not re.fullmatch(r"sha256:[0-9a-f]{64}", fit_hash)
                or (f"`{fit_hash}`" not in profile_line)
            ):
                problems.append("dev evidence report does not match the fit record profile hash")
            if not (
                isinstance(fingerprints, list)
                and fingerprints
                and all(
                    isinstance(d, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", d) and f"`{d}`" in gold_line
                    for d in fingerprints
                )
                and set(fingerprints) == set(re.findall(r"sha256:[0-9a-f]{64}", gold_line))
            ):
                problems.append("dev evidence report does not match the fit record gold provenance")
        except (OSError, UnicodeDecodeError) as exc:
            problems.append(f"dev evidence report cannot be read: {exc}")
    if origin == "production":
        from .load import production_fit_profile_hash

        profile_hash = record.get("production_profile_hash")
        overlay_hash = record.get("production_overlay_hash")
        if (
            not isinstance(profile_hash, str)
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", profile_hash)
            or not isinstance(overlay_hash, str)
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", overlay_hash)
            or production_fit_profile_hash(v)
            not in ((profile_hash,) if require_profile_binding else (profile_hash, overlay_hash))
        ):
            problems.append(
                "production fit record profile hash is missing or does not match the profile inputs; "
                "clear the generated region below the fit overlay marker and rerun the production fit"
            )
        info = record.get("info")
        digests = info.get("production_provenance_digests") if isinstance(info, dict) else None
        if not (
            isinstance(digests, list)
            and digests
            and all(isinstance(d, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", d) for d in digests)
            and digests == sorted(set(digests))
        ):
            problems.append("production fit record needs sorted unique production provenance digests")
        expected = record.get("report_sha256")
        try:
            if report_file is None:
                raise OSError("report path is missing")
            with report_file.open("rb") as handle:
                report_bytes = handle.read()
            actual = "sha256:" + hashlib.sha256(report_bytes).hexdigest()
            if not isinstance(expected, str) or expected != actual:
                problems.append("production evidence report SHA-256 does not match its fit record")
            else:
                report_lines = report_bytes.decode("utf-8").splitlines()
                binding = "- Production profile input hash: " + str(record.get("production_profile_hash"))
                overlay_binding = "- Production overlay input hash: " + str(
                    record.get("production_overlay_hash")
                )
                digest_line = "- Production provenance digests: " + ", ".join(digests or [])
                if (
                    binding not in report_lines
                    or overlay_binding not in report_lines
                    or digest_line not in report_lines
                ):
                    problems.append("production report does not bind its profile hash and provenance digests")
        except (OSError, UnicodeDecodeError, TypeError) as exc:
            problems.append(f"production evidence report cannot be hashed: {exc}")
    if adopted_only or origin == "production" or is_probe:
        problems.extend(_status_problems(record, [k for k in keys if isinstance(k, str)]))
    bound = values if all_keys is None else [k for k in keys if isinstance(k, str)]
    problem = _embedding_binding_problem(
        v, record, sorted(k for k in bound if k.startswith(EMBEDDING_FITTED_PREFIXES))
    )
    if problem is not None:
        problems.append(problem)
    problem = _dedup_binding_problem(
        v, record, sorted(k for k in bound if k.startswith(DEDUP_FITTED_PREFIXES))
    )
    if problem is not None:
        problems.append(problem)
    problem = _vlm_cut_binding_problem(v, record, sorted(k for k in bound if k in VLM_CUT_KEYS))
    if problem is not None:
        problems.append(problem)
    return problems


def _vlm_cut_binding_problem(v: dict[str, Any], record: Mapping[str, Any], cuts: Sequence[str]) -> str | None:
    """T-VLMCAL fix round 1 (F3): a VLM cut stands on the probability scale of one calibration file, so the record it is
    bound to must cite, for the file the profile names, the digest the profile binds (`calibration_sha256`). Each record
    is checked against its own values elsewhere; this pairs a cut of one fit with the digest another fit adopted. Nothing
    is checked while the digest is a sentinel (a `collect` profile consumes no probability)."""
    if not cuts:
        return None
    _, digest = _value_at(v, VLM_DIGEST_KEY)
    _, name = _value_at(v, VLM_ARTIFACT_KEY)
    if not isinstance(digest, str) or not isinstance(name, str):
        return None
    info = record.get("info")
    cited = info.get(CALIBRATOR_ARTIFACTS) if isinstance(info, Mapping) else None
    have = cited.get(name) if isinstance(cited, Mapping) else None
    if have == digest:
        return None
    return (
        f"the VLM cut(s) {', '.join(cuts)} are bound to a fit record that cites {have or 'no hash'} for {name!r}, but "
        f"{VLM_DIGEST_KEY} binds {digest}: a cut on one calibration's probability scale never stands on another's "
        "(R-004); refit the VLM cuts with this calibration file (the fit overlay adopts the file, its digest and the "
        "cuts together), or restore the overlay the fit wrote"
    )


# protocol-bound: the statuses of a fit record's result (fit/result.py) that adopt a value; an `unconfirmed` or `not_run` result
# adopts none (decision 356: an unconfirmed fit never becomes a value)
ADOPTING_STATUSES = ("fitted", "start_retained")


def _status_problems(record: dict[str, Any], keys: list[str]) -> list[str]:
    """T-DEVPROV: each bound key is adopted by a result of the record whose status adopts a value."""
    results = record.get("results")
    problems: list[str] = []
    for key in keys:
        statuses = [
            r.get("status")
            for r in (results if isinstance(results, list) else [])
            if isinstance(r, dict) and isinstance(r.get("values"), dict) and key in r["values"]
        ]
        if not statuses:
            problems.append(f"{key!r} is adopted by no result of the fit record")
        elif any(s not in ADOPTING_STATUSES for s in statuses):
            problems.append(
                f"{key!r} has status {statuses!r} in the fit record: only {' or '.join(ADOPTING_STATUSES)} results are used (decision 356)"
            )
    return problems


# protocol-bound: the fields of the fit record's `embedding_model`
EMBEDDING_IDENTITY = ("model", "repository", "revision")


def _embedding_identity(v: dict[str, Any]) -> tuple[str, Any, Any] | None:
    chosen = g(v, "embedding.main_model.chosen")
    registry = g(v, "models")
    if not isinstance(chosen, str) or not isinstance(registry, dict):
        return None
    if not isinstance(registry.get(chosen), dict):
        return None
    entry = registry[chosen]
    return chosen, entry.get("repository"), entry.get("revision")


def _embedding_binding_problem(v: dict[str, Any], record: dict[str, Any], dependent: list[str]) -> str | None:
    """T-020b: values fitted on the main embedding's scores hold for that model only. The record names the model it
    was fitted on (`embedding_model`: key, repository, revision); a profile whose main model differs is refused."""
    if not dependent:
        return None
    named = record.get("embedding_model")
    if not isinstance(named, dict) or not all(isinstance(named.get(f), str) for f in EMBEDDING_IDENTITY):
        return (
            f"the fit record adopted {dependent} but names no embedding model they were fitted on "
            "(`embedding_model`: model, repository, revision); refit them with the current fit mode"
        )
    fitted = tuple(named[f] for f in EMBEDDING_IDENTITY)
    current = _embedding_identity(v)
    if current != fitted:
        shown = "none" if current is None else f"{current[0]!r} ({current[1]}@{current[2]})"
        return (
            f"{dependent} were fitted on embedding model {fitted[0]!r} ({fitted[1]}@{fitted[2]}), but this profile's "
            f"embedding.main_model.chosen is {shown}: refit them on the chosen model (R-004)"
        )
    return None


def copy_descriptor_identity(values: Mapping[str, Any]) -> dict[str, Any] | None:
    """T-RESID (P5): the copy descriptor (SSCD) a profile names, as the fit record writes it: `model` (the key of `models`),
    `repository`, `revision` and `files` ({path: sha256}); None when the profile names none. One definition for the fit
    writer (`curation.fit.inputs`) and the loader check below."""
    section = values.get("embedding")
    descriptor = section.get("copy_descriptor") if isinstance(section, Mapping) else None
    key = descriptor.get("model") if isinstance(descriptor, Mapping) else None
    registry = values.get("models")
    entry = registry.get(key) if isinstance(registry, Mapping) and isinstance(key, str) else None
    if not isinstance(entry, Mapping):
        return None
    files = entry.get("files")
    held = {
        str(f["path"]): str(f["sha256"])
        for f in (files if isinstance(files, Sequence) and not isinstance(files, str) else ())
        if isinstance(f, Mapping) and "path" in f and "sha256" in f
    }
    return {
        "model": key,
        "repository": entry.get("repository"),
        "revision": entry.get("revision"),
        "files": held,
    }


def _dedup_binding_problem(v: dict[str, Any], record: dict[str, Any], dependent: list[str]) -> str | None:
    """T-RESID (P5): values fitted on the copy descriptor's scores hold for that model file only. A record that names it
    (`dedup_model`) must equal the profile's descriptor; a record without the field is an older record and stays readable."""
    named = record.get("dedup_model")
    if not dependent or named is None:
        return None
    current = copy_descriptor_identity(v)
    if named != current:
        return (
            f"{dependent} were fitted on copy descriptor {named!r}, but this profile's embedding.copy_descriptor is "
            f"{current!r}: refit them on the configured descriptor (R-004)"
        )
    return None


def _fitted_key_problem(v: dict[str, Any], dotted: str) -> str | None:
    exists, cur = _value_at(v, dotted)
    if not exists:
        return "names no key of this profile"
    if cur is INVALID:
        return None  # the schema check reports it
    if isinstance(cur, Sentinel):
        return f"is still the sentinel {cur.name!r}: a fitted key carries a value"
    return None


@rule(
    "fitted_origin",
    "a `fitted` block (written by the fit mode) has origin dev with purpose smoke or production with purpose production; production records require provenance digests and a report hash; each listed key is a fitted value, each evidence file exists, and the fit record beside it (origin, adopted values) agrees with the profile, and with `records` (T-FITMERGE) each key is checked against the record of the evidence report it is bound to; values fitted on the main embedding's scores (enums.EMBEDDING_FITTED_PREFIXES) name that model and match embedding.main_model.chosen (T-020b); `production_use` (T-DEVPROV, decision 355) lets a purpose-production profile carry dev-fitted values only when exactly one chain file (none of purpose smoke) sets `fitted` and declares it, `records` bind every key to an adopting result (fitted or start_retained), and each binding and value equals the dev-fitted overlay `source_overlay` and its models agree in repository and revision; `evidence`, `keys` and `records` are never empty unless `released` (keys a fit gave back to the chain root) is set, and a block that sets it still has non-empty `evidence` and a `records` list whenever it lists a key, and no `evidence` without a key",
)
def _fitted(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    block = v.get("fitted")
    if not isinstance(block, dict):
        return
    origin, purpose = block.get("origin"), v.get("purpose")
    needed = {"dev": "smoke", "production": "production"}.get(origin) if isinstance(origin, str) else None
    use = block.get("production_use")
    if "production_use" in block and origin == "dev":
        # T-DEVPROV (decision 355): dev-tested values in a production profile keep origin `dev`, so the fit record check
        # stays exact; `_production_use` checks the purpose and every other path is unchanged
        needed = None
    if needed is not None and isinstance(purpose, str) and purpose != needed:
        _err(
            ctx,
            "cross",
            "fitted.origin",
            f"values fitted with origin {origin!r} need purpose '{needed}', this profile has purpose '{purpose}': "
            "a production run never reads values fitted on the dev machine (decisions 55 and 61); refit on production data",
        )
    raw_keys = block.get("keys")
    if origin == "production" and not isinstance(block.get("records"), list):
        _err(ctx, "cross", "fitted.records", "production fitted values require per-record evidence bindings")
    keys: list[Any] = raw_keys if isinstance(raw_keys, list) else []
    for i, key in enumerate(keys):
        if isinstance(key, str) and (problem := _fitted_key_problem(v, key)) is not None:
            _err(ctx, "cross", f"fitted.keys[{i}]", f"{key!r} {problem}")
    raw_released = block.get("released")
    evidence_list = block.get("evidence") if isinstance(block.get("evidence"), list) else []
    if not raw_released:
        # the schema lets these lists be empty only for a block that releases keys (T-E2ESRC); any other block keeps the
        # minimum of one report, one key and one record (when `records` is written)
        for field in ("evidence", "keys", "records"):
            if block.get(field) == []:
                _err(
                    ctx,
                    "cross",
                    f"fitted.{field}",
                    f"fitted.{field} must not be empty unless `fitted.released` is set",
                )
    else:
        # a releasing block still binds each fitted key to evidence: the exemption covers only the keys it releases
        if keys and not evidence_list:
            _err(ctx, "cross", "fitted.evidence", "must not be empty while `fitted.keys` lists a fitted key")
        if not keys and evidence_list:
            _err(
                ctx,
                "cross",
                "fitted.evidence",
                "must be empty when `fitted.keys` is empty: no key is bound to it",
            )
        if keys and not isinstance(block.get("records"), list):
            _err(
                ctx,
                "cross",
                "fitted.records",
                "needs `fitted.records` when `fitted.released` is set beside fitted keys: each key is bound to its report",
            )
    for i, key in enumerate(raw_released if isinstance(raw_released, list) else []):
        if not isinstance(key, str):
            continue
        if key in keys:
            _err(
                ctx,
                "cross",
                f"fitted.released[{i}]",
                f"{key!r} is also listed in fitted.keys: a key is fitted or released",
            )
        elif (problem := _fitted_key_problem(v, key)) == "names no key of this profile":
            _err(ctx, "cross", f"fitted.released[{i}]", f"{key!r} {problem}")
    records = block.get("records")
    if "production_use" in block:
        _production_use(v, ctx, root, block, use)
    if isinstance(records, list):
        _fitted_records(v, ctx, root, origin, keys, block.get("evidence"), records, "production_use" in block)
        return
    for i, rel in enumerate(block.get("evidence") or []):
        for problem in _evidence_problems(v, origin, keys, root, rel, None, ctx.inherited):
            _err(ctx, "cross", f"fitted.evidence[{i}]", problem)


@rule(
    "fit_value_provenance",
    "a production profile binds each concrete fit-written value to a checked fit record or a recorded operating point; schema-marked fit inputs are user choices (R-004)",
)
def _fit_value_provenance(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    named = ctx.fit_capable_names
    if not named or v.get("purpose") != "production":
        return
    block, fit = v.get("fitted"), v.get("fit")
    listed = block.get("keys") if isinstance(block, dict) else None
    bound = {k for k in listed if isinstance(k, str)} if isinstance(listed, list) else set()
    points = fit.get("operating_points") if isinstance(fit, dict) else None
    for entry in points if isinstance(points, list) else []:
        keys = entry.get("keys") if isinstance(entry, dict) else None
        if isinstance(keys, list):
            bound.update(k for k in keys if isinstance(k, str))
    for key, sentinel in sorted(named.items()):
        if key in bound:
            continue
        exists, got = (
            (key in ctx.fit_capable_values, ctx.fit_capable_values.get(key))
            if ctx.fit_capable_values is not None
            else _value_at(v, key)
        )
        if exists and got is not INVALID and not isinstance(got, Sentinel):
            _err(
                ctx,
                "cross",
                key,
                f"the profile types {got!r} for a fit-capable key ({sentinel}): "
                "bind it with `fitted` to a checked fit record (R-004)",
            )


# protocol-bound: a bounded parser limit for the dev-fitted overlay a `production_use` block names (a small YAML file)
SOURCE_OVERLAY_MAX_BYTES = 1024 * 1024
# safety-bound: a source overlay is loaded to compare bindings; one that itself declares `production_use` would recurse
_SOURCE_LOAD: ContextVar[bool] = ContextVar("curation_profile_source_overlay_load", default=False)


def _production_use(v: dict[str, Any], ctx: Ctx, root: Path, block: dict[str, Any], use: Any) -> None:
    """T-DEVPROV (decision 355, N151): a production profile may carry values fitted on the dev machine only when it declares
    `fitted.production_use` and every one of them is bound to the dev-fitted overlay `source_overlay` and its fit record."""
    key = "fitted.production_use"
    if block.get("origin") != "dev":
        _err(
            ctx,
            "cross",
            key,
            "origin 'production' is refused with production_use, which is only valid for dev-origin values",
        )
        return
    if v.get("purpose") != "production":
        _err(
            ctx,
            "cross",
            key,
            "dev-tested values in a profile need purpose 'production': a smoke profile is a dev profile",
        )
    if not isinstance(block.get("records"), list):
        _err(
            ctx,
            "cross",
            key,
            "needs `fitted.records`: every dev-tested value is bound to the evidence report that fitted it",
        )
    if _SOURCE_LOAD.get():
        _err(
            ctx,
            "cross",
            key,
            "a source overlay never declares `production_use` itself (it is the dev-fitted file)",
        )
        return
    _chain_problems(ctx, key)
    source = _source_values(ctx, root, use)
    if source is not None:
        _source_problems(v, ctx, block, source)


def _chain_problems(ctx: Ctx, key: str) -> None:
    chain = ctx.fitted_chain
    if chain is None:
        _err(ctx, "cross", key, "the file chain is unknown, so the dev-tested values cannot be checked")
        return
    for f in chain:
        if f.purpose == "smoke":
            _err(
                ctx,
                "cross",
                key,
                f"{f.name} has purpose 'smoke': a production profile never extends a dev profile or the dev-fitted overlay; "
                "the dev-tested values are bound through `source_overlay` instead",
            )
    holders = [f for f in chain if f.sets_fitted]
    if len(holders) != 1:
        # a file that declares `production_use` also sets `fitted` (it sits inside that block), so with one holder the
        # holder is the declaring file: no separate "declared elsewhere" case exists (F4, branch dropped)
        _err(ctx, "cross", key, f"exactly one file of the chain sets `fitted`, found {len(holders)}")


def _source_values(ctx: Ctx, root: Path, use: Any) -> dict[str, Any] | None:
    """The validated values of the dev-fitted overlay named by `source_overlay`, or None after reporting why not."""
    from .config import thaw
    from .load import load_profile  # a load of the source overlay, so its own chain and rules are checked too

    key = "fitted.production_use.source_overlay"
    rel = use.get("source_overlay") if isinstance(use, dict) else None
    if not (isinstance(rel, str) and not P.has_parent_segment(rel) and not P.looks_absolute(rel)):
        return None  # the schema check reports it
    path = fspath.resolve(root / rel)
    if not P.is_under(path, fspath.resolve(root)):
        # reachable: the schema's `relative` check (paths.check_relative) reports the same text under its own code but does
        # not stop this read; this rule's own `cross` problem keeps the read below inside the root
        _err(ctx, "cross", key, f"{rel!r} resolves (links included) to a location outside the project root")
        return None
    try:
        size = path.stat().st_size
    except OSError:
        _err(ctx, "cross", key, f"the source overlay {rel!r} does not exist")
        return None
    if not path.is_file() or size > SOURCE_OVERLAY_MAX_BYTES:
        _err(ctx, "cross", key, f"{rel!r} is not a profile file of at most {SOURCE_OVERLAY_MAX_BYTES} bytes")
        return None
    token = _SOURCE_LOAD.set(True)
    try:
        loaded = load_profile(path, project_root=root)
    except ProfileError as exc:
        _err(ctx, "cross", key, f"the source overlay {rel!r} does not load: {exc.problems[0].format()}")
        return None
    finally:
        _SOURCE_LOAD.reset(token)
    values = thaw(loaded.values)
    held = values.get("fitted") if isinstance(values, dict) else None
    if not (isinstance(held, dict) and held.get("origin") == "dev" and isinstance(held.get("records"), list)):
        _err(
            ctx,
            "cross",
            key,
            f"{rel!r} is not a dev-fitted overlay (a `fitted` block with origin 'dev' and `records`)",
        )
        return None
    if (why := _fit_written_problem(path.read_text(encoding="utf-8"), held)) is not None:
        _err(ctx, "cross", key, f"{rel!r} {why}")
        return None
    out: dict[str, Any] = values
    return out


def _fit_written_problem(text: str, held: dict[str, Any]) -> str | None:
    """Why `text` is not a fit-written overlay, or None. The fit mode writes the `fitted` block only below the marker and the
    hand-written header never carries one (the invariant tests/fit/conftest.py asserts for the dev-fitted file), so a smoke
    profile someone bound to an old record is refused (T-DEVPROV fix round 1, F1). The block must equal the loaded one, so
    a parent file cannot contribute it. A forged generated region still passes: that stays in the hand-copy class (N151)."""
    if FIT_OVERLAY_MARKER not in text:
        return "has no fit overlay marker: a source overlay is the file the fit mode wrote, not a hand-made profile"
    head, region = text.split(FIT_OVERLAY_MARKER, 1)
    try:
        above, below = yaml.safe_load(head) or {}, yaml.safe_load(region) or {}
    except yaml.YAMLError:
        return "has a header or generated region that is not YAML"
    if not isinstance(above, dict) or not isinstance(below, dict):
        return "has a header or generated region that is not a mapping"
    if "fitted" in above:
        return "sets `fitted` above the fit overlay marker: only the fit mode writes it, below the marker"
    if below.get("fitted") != held:
        return "does not hold its `fitted` block in the generated region below the fit overlay marker"
    return None


def _bindings(block: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for entry in block.get("records") or []:
        if isinstance(entry, dict) and isinstance(entry.get("keys"), list):
            out.update({k: entry.get("evidence") for k in entry["keys"] if isinstance(k, str)})
    return out


def _source_problems(v: dict[str, Any], ctx: Ctx, block: dict[str, Any], source: dict[str, Any]) -> None:
    """Every key of this profile's block is a key of the source overlay with the same evidence report and the same value
    (P6: a refit of the overlay makes this profile fail until it is updated), and the models both registries name are one
    repository at one revision (P5: the fit records of the dedup cuts bind no model, so this is the check that exists)."""
    held = _bindings(source["fitted"])
    for key, evidence in _bindings(block).items():
        if key not in held:
            _err(ctx, "cross", "fitted.records", f"{key!r} is not a key the source overlay fitted")
        elif held[key] != evidence:
            _err(
                ctx,
                "cross",
                "fitted.records",
                f"{key!r} is bound to {evidence!r} but the source overlay binds it to {held[key]!r}: "
                "the overlay was refitted, update this profile",
            )
        else:
            here, there = _value_at(v, key), _value_at(source, key)
            if here != there:
                _err(ctx, "cross", key, f"is {here[1]!r} here but {there[1]!r} in the source overlay")
    ours, theirs = v.get("models"), source.get("models")
    if isinstance(ours, dict) and isinstance(theirs, dict):
        for name in sorted(set(ours) & set(theirs)):
            a, b = ours[name], theirs[name]
            for field in ("repository", "revision"):
                if isinstance(a, dict) and isinstance(b, dict) and a.get(field) != b.get(field):
                    _err(
                        ctx,
                        "cross",
                        f"models.{name}.{field}",
                        f"is {a.get(field)!r} here but {b.get(field)!r} in the source overlay the dev-tested values were fitted with",
                    )


def _evidence_problems(
    v: dict[str, Any],
    origin: Any,
    keys: list[Any],
    root: Path,
    rel: Any,
    all_keys: list[Any] | None = None,
    inherited: Mapping[str, Any] | None = None,
    adopted_only: bool = False,
    require_profile_binding: bool = False,
) -> list[str]:
    """Problems of one cited evidence report: it exists, and its fit record agrees with the profile for `keys`."""
    if not (isinstance(rel, str) and not P.has_parent_segment(rel) and not P.looks_absolute(rel)):
        return []  # the schema check reports it
    if not fspath.is_under(fspath.resolve(root / rel), fspath.resolve(root)):
        return [f"the evidence report {rel!r} resolves outside the project root"]
    if not (root / rel).is_file():
        return [f"the evidence report {rel!r} does not exist (R-004)"]
    is_probe = Path(rel).name == PROBE_FIT_RECORD
    record_file = root / rel if is_probe else (root / rel).with_name(FIT_RECORD)
    if not fspath.is_under(fspath.resolve(record_file), fspath.resolve(root)):
        return [f"the fit record beside {rel!r} resolves outside the project root"]
    return _fitted_record_problems(
        v,
        origin,
        keys,
        record_file,
        all_keys,
        inherited,
        adopted_only,
        root / rel,
        require_profile_binding,
        is_probe=is_probe,
    )


def _fitted_records(
    v: dict[str, Any],
    ctx: Ctx,
    root: Path,
    origin: Any,
    keys: list[Any],
    evidence: Any,
    records: list[Any],
    adopted_only: bool = False,
) -> None:
    """T-FITMERGE: each key is bound to the evidence report of the run that fitted it, and is checked against that
    report's record alone. The bindings must cover `fitted.keys` exactly, once each, and `fitted.evidence` must name
    the same reports in the same order (the two lists stay readable without `records`)."""
    entries = [r for r in records if isinstance(r, dict)]
    bound: list[Any] = [k for r in entries if isinstance(r.get("keys"), list) for k in r["keys"]]
    if len(bound) != len(set(map(repr, bound))) or set(map(repr, bound)) != set(map(repr, keys)):
        _err(
            ctx,
            "cross",
            "fitted.records",
            "the records must bind every key of fitted.keys to exactly one evidence report, and no other key",
        )
    if [r.get("evidence") for r in entries] != (evidence if isinstance(evidence, list) else None):
        _err(ctx, "cross", "fitted.evidence", "must list the evidence of fitted.records, in the same order")
    for i, entry in enumerate(entries):
        own = entry.get("keys")
        for problem in _evidence_problems(
            v,
            origin,
            own if isinstance(own, list) else [],
            root,
            entry.get("evidence"),
            keys,
            ctx.inherited,
            adopted_only,
            ctx.profile_mode is not None,
        ):
            _err(ctx, "cross", f"fitted.records[{i}].evidence", problem)


# protocol-bound: FAISS GPU indexes accept k and nprobe up to 2048 (N048)
FAISS_GPU_LIMIT = 2048
# protocol-bound: a multi-index-hashing bucket key is one unsigned 64-bit integer (src/curation/dedup/mih.py)
HASH_KEY_BITS = 64


@rule(
    "dedup_search_limits",
    "dedup.candidate_search: hash_chunks within features.phash_bits; on compute gpu: index.gpu_layout present, k + 1 and nprobe within the FAISS GPU limit",
)
def _search_limits(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    reservation = g(v, "dedup.candidate_search.vram_reservation_gb")
    budget = g(v, "runtime.vram_budget_gb")
    if isinstance(reservation, int | float) and isinstance(budget, int | float) and reservation > budget:
        _err(ctx, "cross", "dedup.candidate_search.vram_reservation_gb", "exceeds runtime.vram_budget_gb")
    scratch = g(v, "dedup.candidate_search.index.gpu_scratch_gb")
    if isinstance(scratch, int | float) and isinstance(reservation, int | float) and scratch >= reservation:
        _err(ctx, "cross", "dedup.candidate_search.index.gpu_scratch_gb", "must be below vram_reservation_gb")
    bits, chunks = g(v, "features.phash_bits"), g(v, "dedup.candidate_search.hash_chunks")
    if isinstance(bits, int) and isinstance(chunks, int) and chunks > bits:
        _err(
            ctx,
            "cross",
            "dedup.candidate_search.hash_chunks",
            f"{chunks} exceeds features.phash_bits ({bits})",
        )
    elif isinstance(bits, int) and isinstance(chunks, int) and -(-bits // chunks) > HASH_KEY_BITS:
        _err(
            ctx,
            "cross",
            "dedup.candidate_search.hash_chunks",
            f"{chunks} chunks of {bits} bits are longer than {HASH_KEY_BITS} bits (the bucket key is one 64-bit integer)",
        )
    if g(v, "dedup.candidate_search.compute") != "gpu":
        return
    index = g(v, "dedup.candidate_search.index")
    if (
        isinstance(index, dict) and "gpu_layout" not in index
    ):  # an invalid value is already reported by the schema
        _err(
            ctx,
            "missing_key",
            "dedup.candidate_search.index.gpu_layout",
            "missing key 'gpu_layout': required when dedup.candidate_search.compute is gpu (replicate or shard: how "
            "several GPUs hold the index)",
        )
    k = g(v, "dedup.candidate_search.k")
    if isinstance(k, int) and k + 1 > FAISS_GPU_LIMIT:  # the search asks k + 1: the query finds itself
        _err(
            ctx,
            "cross",
            "dedup.candidate_search.k",
            f"{k} + 1 exceeds the FAISS GPU limit {FAISS_GPU_LIMIT} (compute is gpu; the search asks k + 1)",
        )
    nprobe = g(v, "dedup.candidate_search.index.nprobe")
    if isinstance(nprobe, int) and nprobe > FAISS_GPU_LIMIT:
        _err(
            ctx,
            "cross",
            "dedup.candidate_search.index.nprobe",
            f"{nprobe} exceeds the FAISS GPU limit {FAISS_GPU_LIMIT} (compute is gpu)",
        )


@rule(
    "tree_relations_pair",
    "concepts.tree.relations lists both parent and child (a pair is asked once; the other direction is the inverse)",
)
def _tree_relations(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    relations = g(v, "concepts.tree.relations")
    if isinstance(relations, list) and not ("parent" in relations and "child" in relations):
        _err(
            ctx,
            "cross",
            "concepts.tree.relations",
            "must hold both parent and child: a pair is labelled once from the lower ordinal and the "
            "other direction is its inverse",
        )


WATERMARK_CUTS = ("slight_min", "medium_min", "obvious_min")


@rule(
    "watermark_cuts",
    "filters.watermark.slight_min < medium_min < obvious_min (a level above another needs a higher cut point)",
)
def _watermark(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    # a cut point still a `fit_from_*` sentinel reads as None and is skipped: the fitted ones must still rise
    previous: tuple[str, float] | None = None
    for key in WATERMARK_CUTS:
        value = g(v, f"filters.watermark.{key}")
        if isinstance(value, bool) or not isinstance(value, int | float):
            continue
        if previous is not None and not previous[1] < value:
            _err(
                ctx,
                "cross",
                f"filters.watermark.{key}",
                f"{value} must be greater than filters.watermark.{previous[0]} ({previous[1]}): "
                "the three levels are ordered slight < medium < obvious",
            )
        previous = (key, float(value))


PRECISION_ORDER = ("watermark_slight", "watermark_medium", "watermark_obvious")


@rule(
    "fit_precision_order",
    "fit.precision_min.watermark_slight <= watermark_medium <= watermark_obvious (the fit cuts rise only if the targets do not fall)",
)
def _precision_order(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    # the set of images at or above a level contains the set at the next level, so with equal or rising targets the
    # loosest cut that meets each target cannot fall from one level to the next; a falling target could
    previous: tuple[str, float] | None = None
    for key in PRECISION_ORDER:
        value = g(v, f"fit.precision_min.{key}")
        if isinstance(value, bool) or not isinstance(value, int | float):
            continue
        if previous is not None and value < previous[1]:
            _err(
                ctx,
                "cross",
                f"fit.precision_min.{key}",
                f"{value} must not be below fit.precision_min.{previous[0]} ({previous[1]}): "
                "the watermark levels are ordered slight <= medium <= obvious",
            )
        previous = (key, float(value))


@rule(
    "fit_confirm_scope",
    "fit.folds is present exactly when fit.confirm_scope is folds, and its min_confirming_folds does not exceed its k (T-FITCV)",
)
def _confirm_scope(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    scope = g(v, "fit.confirm_scope")
    block = g(v, "fit.folds")
    if scope == "folds" and block is None:
        _err(
            ctx,
            "cross",
            "fit.folds",
            "is required when fit.confirm_scope is folds (k and min_confirming_folds)",
        )
    elif scope != "folds" and block is not None:
        _err(
            ctx,
            "cross",
            "fit.folds",
            "is refused unless fit.confirm_scope is folds: it would be ignored (the default scope is test_split)",
        )
    if isinstance(block, dict):
        k, need = g(v, "fit.folds.k"), g(v, "fit.folds.min_confirming_folds")
        if isinstance(k, int) and isinstance(need, int) and need > k:
            _err(ctx, "cross", "fit.folds.min_confirming_folds", f"{need} is more than fit.folds.k ({k})")


@rule(
    "nudenet_cuts",
    "filters.nsfw.nudenet_cuts.suggestive does not exceed .explicit (a suggestive cut above the explicit one never fires)",
)
def _nudenet_cuts(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    low, high = g(v, "filters.nsfw.nudenet_cuts.suggestive"), g(v, "filters.nsfw.nudenet_cuts.explicit")
    if isinstance(low, float) and isinstance(high, float) and low > high:
        _err(ctx, "cross", "filters.nsfw.nudenet_cuts", "suggestive must not exceed explicit")


@rule(
    "nsfw_safe_pair",
    "filters.nsfw.safe_labels and filters.nsfw.safe_probability_max are given together or not at all (a cut without "
    "labels has nothing to sum, labels without a cut would be ignored)",
)
def _nsfw_safe_pair(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    block = g(v, "filters.nsfw")
    if not isinstance(block, dict):
        return
    has_labels, has_cut = "safe_labels" in block, "safe_probability_max" in block
    if has_labels != has_cut:
        missing = "safe_probability_max" if has_labels else "safe_labels"
        _err(
            ctx,
            "cross",
            f"filters.nsfw.{missing}",
            "is required together with its pair (safe_labels and safe_probability_max)",
        )


@rule(
    "onnx_block_matches_adapter",
    "models.<id>.onnx is required by the adapters onnx_detector and onnx_text_detector and refused by the others; an "
    "ONNX entry lists one file and precision fp32; an onnx_detector entry has resize squash or pad and null mean and "
    "std (what the S2 stage enforces at load)",
)
def _onnx_by_adapter(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    registry = g(v, "models")
    if not isinstance(registry, dict):
        return
    for name, entry in registry.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("adapter"), str):
            continue
        where = f"models.{name}"
        adapter = entry["adapter"]
        runs_onnx = adapter in ONNX_ADAPTERS
        if runs_onnx != (entry.get("onnx") is not None):
            _err(
                ctx,
                "cross",
                f"{where}.onnx",
                f"is required by the adapters {', '.join(ONNX_ADAPTERS)} and refused by the others",
            )
        if not runs_onnx:
            continue
        files = entry.get("files")
        if isinstance(files, list) and len(files) != 1:
            _err(ctx, "cross", f"{where}.files", f"must list exactly one file for the adapter {adapter}")
        precision = entry.get("precision")
        if isinstance(precision, str) and precision != "fp32":
            _err(ctx, "cross", f"{where}.precision", f"must be fp32 for the adapter {adapter}")
        inp = entry.get("input")
        if (
            adapter == "onnx_detector"
            and isinstance(inp, dict)
            and (
                inp.get("resize") not in ("squash", "pad")
                or inp.get("mean") is not None
                or inp.get("std") is not None
            )
        ):
            _err(
                ctx,
                "cross",
                f"{where}.input",
                "for the adapter onnx_detector needs resize squash or pad and null mean and std",
            )


_TEXT_INPUT_KEYS = ("multiple_of", "limit_side_len", "limit_type", "max_side_limit", "channel_order")


@rule(
    "text_detector_entry",
    "the adapter onnx_text_detector needs resize multiple_of, the input keys multiple_of, limit_side_len, limit_type, "
    "max_side_limit and channel_order, a mean and std, and a postprocess block; the other adapters take none of them "
    "(enums.TEXT_DETECTOR_ADAPTERS)",
)
def _text_detector_entry(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    registry = g(v, "models")
    if not isinstance(registry, dict):
        return
    for name, entry in registry.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("adapter"), str):
            continue
        where, adapter = f"models.{name}", entry["adapter"]
        needs = adapter in TEXT_DETECTOR_ADAPTERS
        if needs != ("postprocess" in entry):
            _err(
                ctx,
                "cross",
                f"{where}.postprocess",
                f"is required by the adapter {TEXT_DETECTOR_ADAPTERS[0]} and refused by the others",
            )
        inp = entry.get("input")
        if not isinstance(inp, dict):
            continue
        for key in _TEXT_INPUT_KEYS:
            if needs and key not in inp:
                _err(ctx, "cross", f"{where}.input.{key}", f"the adapter {adapter} needs it")
            if not needs and key in inp:
                _err(ctx, "cross", f"{where}.input.{key}", f"the adapter {adapter} takes no {key}")
        resize = inp.get("resize")
        if resize is not INVALID and needs != (resize == "multiple_of"):
            _err(
                ctx,
                "cross",
                f"{where}.input.resize",
                "multiple_of is the resize of the adapter onnx_text_detector and of no other adapter",
            )
        if needs and (inp.get("mean") is None or inp.get("std") is None):
            _err(ctx, "cross", f"{where}.input", f"the adapter {adapter} needs a mean and std")
        cap, step = inp.get("max_side_limit"), inp.get("multiple_of")
        if (
            needs
            and isinstance(cap, int)
            and isinstance(step, int)
            and not isinstance(cap, bool)
            and not isinstance(step, bool)
            and step > cap
        ):
            _err(ctx, "cross", f"{where}.input.multiple_of", "must not exceed input.max_side_limit")


@rule(
    "nudenet_head_consistent",
    "an enabled gpu_pass.heads.nudenet maps a class to explicit, holds min_nsfw_level null exactly when run_on.mode is "
    "all, and needs the nsfw_level head for the gate (what the S2 stage enforces at load)",
)
def _nudenet_head(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    head = g(v, "gpu_pass.heads.nudenet")
    if (
        not isinstance(head, dict) or head.get("enabled") is not True
    ):  # a disabled head is not read by the stage
        return
    where = "gpu_pass.heads.nudenet"
    levels = head.get("class_levels")
    if isinstance(levels, dict) and INVALID not in levels.values() and "explicit" not in levels.values():
        _err(
            ctx,
            "cross",
            f"{where}.class_levels",
            "maps no class to explicit: the signal nudenet_explicit would never exist",
        )
    run = head.get("run_on")
    if not isinstance(run, dict) or run.get("mode") not in ("all", "nsfw_level_at_least"):
        return
    cut = run.get("min_nsfw_level")
    if cut is INVALID:
        return
    if run["mode"] == "all":
        if cut is not None:
            _err(ctx, "cross", f"{where}.run_on.min_nsfw_level", "must be null when mode is all")
    else:
        if cut is None:
            _err(
                ctx, "cross", f"{where}.run_on.min_nsfw_level", "is required when mode is nsfw_level_at_least"
            )
        if g(v, "gpu_pass.heads.nsfw_level.enabled") is False:
            _err(
                ctx,
                "cross",
                f"{where}.run_on.mode",
                "nsfw_level_at_least needs gpu_pass.heads.nsfw_level.enabled (the gate reads it)",
            )


@rule(
    "vram_zero_only_for_cpu_onnx",
    "models.<id>.vram_gb is 0 only for an ONNX-adapter entry whose onnx.provider is cpu (it holds no VRAM)",
)
def _vram_zero(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    registry = g(v, "models")
    if not isinstance(registry, dict):
        return
    for name, entry in registry.items():
        if not isinstance(entry, dict):
            continue
        vram, onnx = entry.get("vram_gb"), entry.get("onnx")
        on_cpu = (
            entry.get("adapter") in ONNX_ADAPTERS and isinstance(onnx, dict) and onnx.get("provider") == "cpu"
        )
        if isinstance(vram, float) and vram == 0.0 and not on_cpu:
            _err(
                ctx,
                "cross",
                f"models.{name}.vram_gb",
                f"0 is accepted only with an ONNX adapter ({', '.join(ONNX_ADAPTERS)}) on the cpu provider",
            )


def _check_location(kind: str, text: str, backend: str, root: Path) -> str | None:
    schemes = STORAGE_BACKENDS[backend]
    parts = P.uri_parts(text)
    if kind == "location_data":
        if schemes:
            if parts is None or parts[0] not in schemes or not parts[1].strip("/"):
                return f"storage.backend {backend!r} needs a URI with scheme {' or '.join(schemes)} (scheme://bucket/prefix)"
            return None
        if parts is not None:
            return f"{text!r} is a URI but storage.backend {backend!r} stores at a path; set storage.backend to an object backend"
        return P.check_data_path(root, text)
    # location_input: a registered URI is allowed only where the backend has schemes; otherwise a path
    if parts is not None:
        if parts[0] not in schemes:
            return f"scheme {parts[0]!r} is not registered for storage.backend {backend!r}"
        if not parts[1].strip("/"):
            return f"{text!r} names no bucket or prefix after the scheme"
        return None
    return P.check_data_path(root, text)


@rule(
    "paths_contained",
    "configured paths resolve (links included) inside the project unless the key may point anywhere; credentials only under .secrets/",
)
def _paths(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    backend = g(v, "storage.backend")
    inputs: list[tuple[str, Path]] = []
    writes: list[tuple[str, Path]] = []
    for use in ctx.path_uses:
        message: str | None
        if use.kind in ("project_dir", "project_dir_write"):
            message = P.check_project_dir(root, use.text)
            if message is None and use.kind == "project_dir_write":
                writes.append((use.path, P.resolve_location(root, use.text)))
        elif use.kind == "data_path":
            message = P.check_data_path(root, use.text)
            if message is None:
                writes.append((use.path, P.resolve_location(root, use.text)))
        elif use.kind == "secret_path":
            message = P.check_secret_path(root, use.text)
        elif use.kind in ("relative", "relative_write"):
            message = P.check_relative(root, use.text)
            if message is None and use.kind == "relative_write":
                writes.append((use.path, P.resolve_location(root, use.text)))
        elif use.kind == "data_relative_write":
            data_root = g(v, "storage.data_root")
            base = (
                P.resolve_location(root, data_root)
                if isinstance(data_root, str) and P.uri_parts(data_root) is None
                else root
            )
            message = P.check_relative(base, use.text)
            if message is None and isinstance(data_root, str) and P.uri_parts(data_root) is None:
                writes.append((use.path, P.resolve_location(base, use.text)))
        elif use.kind.startswith("component_write:"):
            message = None
            parent = g(v, use.kind.removeprefix("component_write:"))
            if isinstance(parent, str):
                parent_path = P.resolve_location(root, parent)
                child = fspath.resolve(parent_path / use.text)
                if child == parent_path or not fspath.is_under(child, parent_path):
                    message = "resolves outside its configured parent"
                else:
                    writes.append((use.path, child))
        elif use.kind == "model_file":
            message = None
            model_id = use.path.removeprefix("models.").split(".files[", 1)[0]
            models = v.get("models")
            model = models.get(model_id) if isinstance(models, dict) else None
            models_dir = g(v, "paths.models_dir")
            if isinstance(model, dict) and isinstance(models_dir, str):
                custom = model.get("path")
                base = P.resolve_location(root, custom if isinstance(custom, str) else models_dir)
                parent = base if isinstance(custom, str) else fspath.resolve(base / model_id)
                if not fspath.is_under(parent, base):
                    message = "model folder resolves outside paths.models_dir"
                else:
                    message = P.check_relative(parent, use.text)
                    if message is None and custom is None:
                        writes.append((use.path, P.resolve_location(parent, use.text)))
        elif backend in STORAGE_BACKENDS:
            message = _check_location(use.kind, use.text, str(backend), root)
            if message is None and P.uri_parts(use.text) is None:
                target = (use.path, P.resolve_location(root, use.text))
                (inputs if use.kind == "location_input" else writes).append(target)
        else:
            message = None  # the backend itself failed validation
        if message:
            ctx.error("path", use.path, use.mark, message)
    for wpath, wloc in writes:
        for ipath, iloc in inputs:
            if fspath.is_nested(wloc, iloc):
                ctx.error(
                    "path",
                    wpath,
                    ctx.marks.get(wpath),
                    f"is a writable location overlapping the read-only input root {ipath} (inputs are never written)",
                )


@rule(
    "source_roots_disjoint",
    "no two input.sources[] have the same root or one root inside another, after resolving links (decision 284)",
)
def _source_roots(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    sources = g(v, "input.sources")
    if not isinstance(sources, list):
        return
    pairs = [
        (item.get("id"), item.get("root")) if isinstance(item, dict) else (None, None) for item in sources
    ]
    for n, message in P.source_root_conflicts(root, pairs):
        _err(ctx, "cross", f"input.sources[{n}].root", message)


@rule(
    "source_root_data_root_disjoint",
    "no input.sources[].root is the same place as storage.data_root or inside or around it, after resolving links "
    "(the pipeline's output is never listed as input)",
)
def _source_data_root(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    sources = g(v, "input.sources")
    if not isinstance(sources, list):
        return
    pairs = [
        (item.get("id"), item.get("root")) if isinstance(item, dict) else (None, None) for item in sources
    ]
    for n, message in P.source_data_root_conflicts(root, pairs, g(v, "storage.data_root")):
        _err(ctx, "cross", f"input.sources[{n}].root", message)


@rule(
    "info_root_disjoint",
    "input.sources[].info_root is null on a free_style source and never overlaps any source's root, another "
    "info_root or storage.data_root",
)
def _info_root(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    sources = g(v, "input.sources")
    data_root = g(v, "storage.data_root")
    if not isinstance(sources, list):
        return
    for n, item in enumerate(sources):
        info = item.get("info_root") if isinstance(item, dict) else None
        if not isinstance(info, str) or not info:
            continue
        path = f"input.sources[{n}].info_root"
        if item.get("mode") != "folder":
            _err(
                ctx,
                "cross",
                path,
                "is set on a free_style source: an info tree mirrors concept folders; set null",
            )
            continue
    labelled = [
        (f"input.sources[{n}]", item.get("root"), item.get("info_root"))
        for n, item in enumerate(sources)
        if isinstance(item, dict)
    ]
    for label, message in P.info_root_conflicts(root, labelled, data_root):
        _err(ctx, "cross", f"{label}.info_root", message)


@rule(
    "adopt_stale_config_stages",
    "runtime.adopt_stale_config lists each per-shard stage that can keep shards (decode, gpu_pass, concept_scores) once",
)
def _adopt_stale_config(v: dict[str, Any], ctx: Ctx, root: Path) -> None:
    listed = g(v, "runtime.adopt_stale_config")
    if listed is None:  # absent (the key is optional: nothing is kept) or already refused by the shape check
        return
    for index, message in adopt_problems(listed):
        path = "runtime.adopt_stale_config" if index is None else f"runtime.adopt_stale_config[{index}]"
        _err(ctx, "cross", path, message)


RULE_INDEX: tuple[tuple[str, str], ...] = tuple((rid, desc) for rid, desc, _ in RULES)


def run_rules(values: dict[str, Any], ctx: Ctx, root: Path) -> None:
    for _, _, fn in RULES:
        fn(values, ctx, root)
