"""T-CTXGEN turn 1: decision 327 (a role with no backend binds `vlm.backends.main`, reported) and the ordered
multi-image `generate` request of the client (labels, request hash, byte cap, one ledger call).

Every network test runs against a loopback TEST DOUBLE (`doubles.py`); a double is never live evidence: it shows what
the client sends and what it does with an answer of the assumed shape. Linux and Python 3.11: nothing here depends on
the platform (loopback sockets, JSON, hashlib)."""

from __future__ import annotations

import base64
import dataclasses
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from curation.cli.outcome import from_adjudication, role_backend_lines
from curation.storage import Storage
from curation.vlm import VlmClient, VlmConfigError, VlmRequest, VlmSettings
from curation.vlm.adapters import get_adapter
from curation.vlm.adapters.base import BuildInput, LabelledImage
from curation.vlm.errors import RequestTooLarge
from curation.vlm.images import PreparedImage
from curation.vlm.ledger import CallLedger, StorageLedgerStore
from curation.vlm.stage import StageSummary, _plain
from doubles import Double, Reply, openai_reply
from vlm_helpers import DUMMY_KEYS, LETTERS, dict_config, image_bytes, make_profile, write_key

ROLES = ("scorer", "keyword_scorer", "teacher", "relation_labeler", "context_writer")
IMGS = (
    image_bytes((40, 20), "PNG", color=(200, 10, 10)),
    image_bytes((30, 30), "PNG", color=(10, 200, 10)),
    image_bytes((20, 40), "PNG", color=(10, 10, 200)),
)
LABELS = ("Image 1:", "Image 2:", "Image 3:")
ANSWER = json.dumps({"keywords": ["red square"], "description": "A red square.", "language": "English"})
OK_TEXT = lambda r: Reply(200, openai_reply(None, content=ANSWER))  # noqa: E731


def ctx_req(
    i: int = 0, *, images: tuple[bytes, ...] = IMGS, labels: tuple[str, ...] = LABELS, **kw: Any
) -> VlmRequest:
    return VlmRequest(
        request_id=f"c{i}",
        role="context_writer",
        prompt_text="Describe the folder.",
        images=images,
        image_labels=labels,
        **kw,
    )


@pytest.fixture
def clients() -> Iterator[list[VlmClient]]:
    made: list[VlmClient] = []
    yield made
    for c in made:
        c.close()


def ctx_client(
    root: Path,
    store: Storage,
    d: Double,
    made: list[VlmClient],
    tweak: Callable[[dict[str, Any]], None] | None = None,
) -> VlmClient:
    settings = VlmSettings.from_config(
        make_profile(root, urls={"main": d.url}, budgets={"main": 100}, tweak=tweak),
        root,
        ("scorer", "context_writer"),
    )
    client = VlmClient(settings, store, sleep=lambda s: None)
    made.append(client)
    return client


def spent(client: VlmClient, store: Storage) -> int:
    return CallLedger(StorageLedgerStore(store), client.settings.ledger_folder).count(
        client.settings.backends["main"]
    )


def cap(value: int) -> Callable[[dict[str, Any]], None]:
    def apply(data: dict[str, Any]) -> None:
        data["vlm"]["backends"]["main"]["max_request_image_bytes"] = value

    return apply


# ---- decision 327 ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("form", ["null", "absent"])
def test_ctxgen_a_role_without_a_backend_binds_main_and_is_reported(role: str, form: str, root: Path) -> None:
    cfg = dict_config(root)
    explicit = VlmSettings.from_config(cfg.set(f"vlm.roles.{role}.backend", "main"), root, (role,))
    if form == "null":
        cfg.set(f"vlm.roles.{role}.backend", None)
    else:
        cfg.delete(f"vlm.roles.{role}.backend")
    s = VlmSettings.from_config(cfg, root, (role,))
    assert s.roles[role].backend == "main" and set(s.backends) == {"main"}
    assert s.defaulted_roles == {role} and explicit.defaulted_roles == frozenset()
    assert s.role_backends() == [{"role": role, "backend": "main", "backend_defaulted": True}]
    assert explicit.role_backends() == [{"role": role, "backend": "main", "backend_defaulted": False}]
    # pre-mortem 1: the S7 stage hash and answer key walk every role field; a defaulted main asks what a written one does
    assert _plain(s.roles[role]) == _plain(explicit.roles[role])


@pytest.mark.parametrize("role", ROLES)
def test_ctxgen_a_defaulted_role_without_a_main_backend_is_refused(role: str, root: Path) -> None:
    cfg = dict_config(root)
    cfg.values["vlm"]["backends"]["local"] = cfg.values["vlm"]["backends"].pop("main")
    cfg.set(f"vlm.roles.{role}.backend", None)
    with pytest.raises(VlmConfigError, match=rf"vlm\.roles\.{role}\.backend: .*vlm\.backends\.main"):
        VlmSettings.from_config(cfg, root, (role,))


def test_ctxgen_a_named_backend_is_still_bound_and_an_unknown_name_refused(root: Path) -> None:
    cfg = dict_config(root)
    write_key(root, DUMMY_KEYS["cloud_claude"], "sk-DUMMY-ctxgen")
    s = VlmSettings.from_config(cfg.set("vlm.roles.teacher.backend", "cloud_claude"), root, ("teacher",))
    assert s.roles["teacher"].backend == "cloud_claude" and s.defaulted_roles == frozenset()
    with pytest.raises(VlmConfigError, match=r"vlm\.backends\.nope"):
        VlmSettings.from_config(cfg.set("vlm.roles.teacher.backend", "nope"), root, ("teacher",))


def test_ctxgen_the_s7_outcome_names_each_role_backend_and_the_default() -> None:
    summary = StageSummary(
        "h",
        [],
        0,
        None,
        0,
        {},
        role_backends=[
            {"role": "keyword_scorer", "backend": "cloud_claude", "backend_defaulted": False},
            {"role": "scorer", "backend": "main", "backend_defaulted": True},
        ],
    )
    lines = from_adjudication(summary).lines
    assert lines[:2] == (
        "role keyword_scorer: backend cloud_claude",
        "role scorer: backend main (no backend set: vlm.backends.main, decision 327)",
    )
    stopped = dataclasses.replace(summary, stopped="budget_exhausted", chunks_not_run=1)
    assert from_adjudication(stopped).lines == role_backend_lines(summary)


# ---- the ordered images form --------------------------------------------------------------------------------------------


def test_ctxgen_images_go_in_one_request_as_label_then_image_in_order(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], clients: list[VlmClient]
) -> None:
    d = make_double(OK_TEXT)
    client = ctx_client(root, posix_store, d, clients)
    (out,) = client.run([ctx_req()])
    assert out.error is None and out.result is not None
    res = out.result
    assert d.count == 1 and spent(client, posix_store) == 1  # one request, one ledger call
    content = d.received[0].json["messages"][0]["content"]
    assert [p["type"] for p in content] == ["text", "image_url"] * 3 + ["text"]
    assert [content[2 * i]["text"] for i in range(3)] == list(LABELS)
    sent = [base64.b64decode(content[2 * i + 1]["image_url"]["url"].split(",", 1)[1]) for i in range(3)]
    assert sent == list(IMGS) and content[-1]["text"] == "Describe the folder."
    assert res.status == "ok" and res.parsed["keywords"] == ["red square"]
    assert res.image_sent is None and [(s.width, s.height) for s in res.images_sent] == [
        (40, 20),
        (30, 30),
        (20, 40),
    ]
    assert res.role == "context_writer" and res.backend == "main"


def test_ctxgen_the_request_hash_follows_every_image_its_order_and_its_label(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], clients: list[VlmClient]
) -> None:
    d = make_double(OK_TEXT)
    client = ctx_client(root, posix_store, d, clients)
    other = image_bytes((40, 20), "PNG", color=(201, 10, 10))
    reqs = [
        ctx_req(0),
        ctx_req(1),  # the same images: the same hash
        ctx_req(2, images=(IMGS[0], IMGS[1], other)),
        ctx_req(3, images=(IMGS[1], IMGS[0], IMGS[2])),
        ctx_req(4, labels=("Image 1:", "Image 2:", "Picture 3:")),
        ctx_req(5, images=IMGS[:2], labels=LABELS[:2]),
    ]
    hashes = [o.result.request_hash for o in client.run(reqs) if o.result is not None]
    assert len(hashes) == 6 and hashes[0] == hashes[1]
    assert len({hashes[0], *hashes[2:]}) == 5


def test_ctxgen_the_byte_cap_refuses_before_any_count_and_admits_the_exact_limit(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], clients: list[VlmClient]
) -> None:
    total = sum(len(b) for b in IMGS)
    d = make_double(OK_TEXT)
    over = ctx_client(root, posix_store, d, clients, tweak=cap(total - 1))
    (out,) = over.run([ctx_req()])
    assert isinstance(out.error, RequestTooLarge) and not out.sent
    assert "vlm.backends.main.max_request_image_bytes" in str(out.error)
    assert d.count == 0 and spent(over, posix_store) == 0
    single = VlmRequest("s0", "scorer", "Which option?", image=IMGS[0], answer_letters=LETTERS)
    small = ctx_client(root, posix_store, d, clients, tweak=cap(len(IMGS[0]) - 1))
    (one,) = small.run([single])
    assert isinstance(one.error, RequestTooLarge) and d.count == 0  # the cap holds for the one-image form too
    exact = ctx_client(root, posix_store, d, clients, tweak=cap(total))
    (ok,) = exact.run([ctx_req(1)])
    assert ok.error is None and d.count == 1


@pytest.mark.parametrize(
    "kw, message",
    [
        ({"labels": LABELS[:2]}, "one non-empty label per image"),
        ({"labels": ("Image 1:", " ", "Image 3:")}, "one non-empty label per image"),
        ({"image": IMGS[0]}, "both image and images"),
        ({"image_paths": ("/a.png",)}, "image_paths needs one entry per image"),
        ({"images": (), "labels": LABELS}, "need the images form"),
    ],
)
def test_ctxgen_a_malformed_images_request_is_refused_unsent(
    kw: dict[str, Any],
    message: str,
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    clients: list[VlmClient],
) -> None:
    d = make_double(OK_TEXT)
    client = ctx_client(root, posix_store, d, clients)
    (out,) = client.run([ctx_req(**kw)])
    assert isinstance(out.error, VlmConfigError) and message in str(out.error)
    assert d.count == 0 and spent(client, posix_store) == 0


def test_ctxgen_a_scoring_role_keeps_the_one_image_form(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], clients: list[VlmClient]
) -> None:
    d = make_double(OK_TEXT)
    client = ctx_client(root, posix_store, d, clients)
    bad = VlmRequest("s", "scorer", "Which option?", answer_letters=LETTERS, images=IMGS, image_labels=LABELS)
    (out,) = client.run([bad])
    assert isinstance(out.error, VlmConfigError) and "only in a generate request" in str(out.error)
    assert d.count == 0


def _prepared(data: bytes) -> PreparedImage:
    return PreparedImage(
        data=data,
        mime="image/png",
        width=1,
        height=1,
        source_width=1,
        source_height=1,
        resized=False,
        sha256="x",
    )


@pytest.mark.parametrize("backend", ["main", "cloud_claude", "cloud_gemini"])
def test_ctxgen_every_adapter_puts_a_label_before_each_image_and_the_prompt_last(
    backend: str, root: Path
) -> None:
    for name, rel in DUMMY_KEYS.items():
        write_key(root, rel, f"sk-DUMMY-{name}")
    cfg = dict_config(root).set("vlm.roles.context_writer.backend", backend)
    s = VlmSettings.from_config(cfg, root, ("context_writer",))
    b, role = s.backends[backend], s.roles["context_writer"]
    images = tuple(
        LabelledImage(label, _prepared(data), None) for label, data in zip(LABELS, IMGS, strict=True)
    )
    inp = BuildInput(
        backend=b,
        role=role,
        image=None,
        image_path=None,
        prompt_text="P",
        effective_mode="generate",
        max_tokens=role.max_tokens,
        logprobs_requested=False,
        output_format="none",
        schema=None,
        schema_name=None,
        dropped={},
        images=images,
    )
    body = get_adapter(b.provider).build(inp).body
    if b.provider == "gemini":
        parts = body["contents"][0]["parts"]
        texts = [p.get("text") for p in parts]
        data = [base64.b64decode(p["inlineData"]["data"]) for p in parts if "inlineData" in p]
    else:
        parts = body["messages"][0]["content"]
        texts = [p.get("text") for p in parts]
        key = "image_url" if b.provider == "openai_compatible" else "source"
        data = [
            base64.b64decode(
                p["image_url"]["url"].split(",", 1)[1] if key == "image_url" else p["source"]["data"]
            )
            for p in parts
            if key in p
        ]
    assert texts == ["Image 1:", None, "Image 2:", None, "Image 3:", None, "P"]
    assert data == list(IMGS)
