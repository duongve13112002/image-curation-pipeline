"""Override-effect tests for the evaluate and fetch stages and for the validation-only fields, plus a
value-refusal test for every remaining experiment profile field (labelled doubles, CPU only)."""

import hashlib
import io
import json
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("torch")  # absent from the CPU CI profile
pytest.importorskip("transformers")

from experiments.aesthetic.dataset_fetch import fetch_datasets
from experiments.aesthetic.evaluate_cli import evaluate_profile
from experiments.aesthetic.profile import load_profile
from experiments.aesthetic.score_cli import score_profile
from experiments.aesthetic.stage_harness import Concurrency, build_tower, make_world, read_sizes
from experiments.aesthetic.test_config_stage_effect import _score
from experiments.aesthetic.test_profile import _ready_profile


@pytest.fixture(scope="module")
def tower(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_tower(tmp_path_factory.mktemp("tower"))


# ---- evaluate stage ---------------------------------------------------------------------------------


def _evaluate(base: Path, tower: Path, monkeypatch: pytest.MonkeyPatch, mutate: Any = None) -> dict[str, Any]:
    w = make_world(base, tower)
    assert "error" not in _score(w, monkeypatch)
    if mutate is not None:
        mutate(w)
    sizes = read_sizes(monkeypatch)
    try:
        out = evaluate_profile(w.p, w.base, w.profile_path)
    except ValueError as error:
        return {"error": str(error)}
    return {"path": out, "report": json.loads(out.read_text(encoding="utf-8")), "sizes": set(sizes)}


def _other_table(w: Any) -> None:
    """A second scored table with another provenance (leak=yes), built by the real score stage."""
    w.p["scoring"]["leak"] = "yes"
    w.p["paths"].update(
        score_table=w.base / "state" / "alt-scores.parquet",
        score_shards=w.base / "state" / "alt-score-shards",
    )
    score_profile(w.p, w.profile_path, w.base)  # evaluation now reads this table


_EVALUATE: dict[str, Callable[[Any], None]] = {
    "metrics.human_low_cut": lambda w: w.p["metrics"].update(human_low_cut=10.5),  # test humans: 10, 11, 12
    "metrics.flag_cut": lambda w: w.p["metrics"].update(flag_cut=-1000.0),
    "paths.evidence_report": lambda w: w.p["paths"].update(
        evidence_report=w.base / "evidence" / "aesthetic" / "alt.json"
    ),
    "download.chunk_bytes": lambda w: w.p["download"].update(chunk_bytes=64),
    "artifacts.sha256": lambda w: w.p["artifacts"][0].update(sha256="0" * 64),
    "paths.score_table": _other_table,
}


@pytest.mark.parametrize("field", sorted(_EVALUATE))
def test_evaluate_field_override_changes_observed_behavior(
    field: str, tmp_path: Path, tower: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = _evaluate(tmp_path / "base", tower, monkeypatch)
    over = _evaluate(tmp_path / "over", tower, monkeypatch, _EVALUATE[field])
    assert "error" not in base, base
    if field in {"metrics.human_low_cut", "metrics.flag_cut"}:
        assert "error" not in over, over
        key = {"metrics.human_low_cut": "human_low", "metrics.flag_cut": "flagged"}[field]
        assert over["report"]["metrics"][key] != base["report"]["metrics"][key], key
    elif field == "paths.evidence_report":
        assert (base["path"].name, over["path"].name) == ("report.json", "alt.json")
    elif field == "download.chunk_bytes":
        assert base["sizes"] == {128} and over["sizes"] == {64}
    elif field == "artifacts.sha256":
        assert "lineage" in over["error"]
    else:
        assert (base["report"]["leak"], over["report"]["leak"]) == ("unknown", "yes")


# ---- fetch stage -------------------------------------------------------------------------------------


class Response:
    status = 200
    headers: dict[str, str] = {}

    def __init__(self, payload: bytes, reads: list[int]) -> None:
        self.payload, self.reads, self.offset = payload, reads, 0

    def __enter__(self) -> "Response":
        return self

    def __exit__(self, *args: Any) -> None:
        pass

    def read(self, size: int) -> bytes:
        self.reads.append(size)
        data = self.payload[self.offset : self.offset + size]
        self.offset += len(data)
        return data


class Opener:
    """Labelled double of the HTTP opener: serves in-memory archives, records every request."""

    def __init__(self, payloads: dict[str, bytes], *, offline: bool = False) -> None:
        self.payloads, self.offline = payloads, offline
        self.calls: list[tuple[str, float]] = []
        self.reads: list[int] = []
        self.pool = Concurrency(0.15)

    def __call__(self, request: Any, timeout: float) -> Response:
        return self.pool.wrap(self._open)(request, timeout)  # type: ignore[no-any-return]

    def _open(self, request: Any, timeout: float) -> Response:
        self.calls.append((request.full_url, timeout))
        if self.offline:
            raise OSError("double offline")
        return Response(self.payloads[request.full_url], self.reads)


def _zip(text: str) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("x/item.txt", text * 20)
    return data.getvalue()


def _fetch(
    tmp_path: Path,
    name: str,
    mutate: Callable[[dict[str, Any], list[dict[str, Any]], Path], None] | None,
    *,
    ledger_name: str = "ledger.json",
) -> dict[str, Any]:
    root = tmp_path / name
    datasets = root / "data" / "datasets"
    datasets.mkdir(parents=True)
    payloads = {f"https://example.org/{n}.zip": _zip(n) for n in ("a", "b")}
    entries = [
        {
            "category": "dataset",
            "id": n,
            "path": datasets / f"{n}.zip",
            "url": f"https://example.org/{n}.zip",
            "revision": "a" * 40,
            "filename": f"{n}.zip",
            "size": len(payloads[f"https://example.org/{n}.zip"]),
            "sha256": hashlib.sha256(payloads[f"https://example.org/{n}.zip"]).hexdigest(),
        }
        for n in ("a", "b")
    ]
    settings: dict[str, Any] = {
        "budget_bytes": 100_000,
        "extract_budget_bytes": 10_000,
        "workers": 1,
        "timeout_seconds": 5,
        "chunk_bytes": 16,
        "retries": 0,
    }
    ledger = datasets / ledger_name
    if mutate is not None:
        mutate(settings, entries, ledger)
    opener = Opener(payloads, offline=bool(settings.pop("_offline", False)))
    rec: dict[str, Any] = {"ledger": ledger, "opener": opener}
    try:
        rec["result"] = fetch_datasets(root, entries, settings, ledger, opener=opener)
    except (OSError, ValueError) as error:
        rec["error"] = str(error)
    rec["peak"] = opener.pool.peak
    return rec


def _offline_single(retries: int) -> Callable[[dict[str, Any], list[dict[str, Any]], Path], None]:
    def mutate(settings: dict[str, Any], entries: list[dict[str, Any]], ledger: Path) -> None:
        settings.update(retries=retries, _offline=True)
        del entries[1:]

    return mutate


def _set(**values: Any) -> Callable[[dict[str, Any], list[dict[str, Any]], Path], None]:
    return lambda s, e, _ledger: s.update(values)


def _entry0(**values: Any) -> Callable[[dict[str, Any], list[dict[str, Any]], Path], None]:
    return lambda s, e, _ledger: e[0].update(values)


_FETCH_FIELDS = (
    "download.budget_bytes",
    "download.extract_budget_bytes",
    "download.workers",
    "download.timeout_seconds",
    "download.chunk_bytes",
    "download.retries",
    "paths.download_ledger",
    "artifacts.url",
    "artifacts.path",
    "artifacts.sha256",
    "artifacts.size",
    "artifacts.revision",
    "artifacts.filename",
    "artifacts.category",
)


@pytest.mark.parametrize("field", _FETCH_FIELDS)
def test_fetch_field_override_changes_observed_behavior(field: str, tmp_path: Path) -> None:
    base = _fetch(tmp_path, "base", None)
    assert "error" not in base, base
    if field == "download.budget_bytes":
        over = _fetch(tmp_path, "over", _set(budget_bytes=10))
        assert "budget" in over["error"]
    elif field == "download.extract_budget_bytes":
        over = _fetch(tmp_path, "over", _set(extract_budget_bytes=1))
        assert "extraction budget" in over["error"]
    elif field == "download.workers":
        over = _fetch(tmp_path, "over", _set(workers=2))
        assert base["peak"] == 1 and over["peak"] == 2
    elif field == "download.timeout_seconds":
        over = _fetch(tmp_path, "over", _set(timeout_seconds=9))
        assert {t for _, t in base["opener"].calls} == {5} and {t for _, t in over["opener"].calls} == {9}
    elif field == "download.chunk_bytes":
        over = _fetch(tmp_path, "over", _set(chunk_bytes=32))
        assert (max(base["opener"].reads), max(over["opener"].reads)) == (16, 32)
    elif field == "download.retries":
        low, high = _fetch(tmp_path, "low", _offline_single(0)), _fetch(tmp_path, "high", _offline_single(2))
        assert (len(low["opener"].calls), len(high["opener"].calls)) == (1, 3)
    elif field == "paths.download_ledger":
        over = _fetch(tmp_path, "over", None, ledger_name="other-ledger.json")
        assert (base["ledger"].name, over["ledger"].name) == ("ledger.json", "other-ledger.json")
        assert over["ledger"].is_file() and not (over["ledger"].parent / "ledger.json").exists()
        assert json.loads(over["ledger"].read_text(encoding="utf-8"))["reserved_bytes"] > 0
    elif field == "artifacts.url":
        b_payload = base["opener"].payloads["https://example.org/b.zip"]
        over = _fetch(
            tmp_path,
            "over",
            _entry0(
                url="https://example.org/b.zip",
                sha256=hashlib.sha256(b_payload).hexdigest(),
                size=len(b_payload),
            ),
        )
        assert over["opener"].calls[0][0] == "https://example.org/b.zip"
        assert base["opener"].calls[0][0] == "https://example.org/a.zip"
    elif field == "artifacts.path":
        over = _fetch(
            tmp_path,
            "over",
            lambda s, e, _ledger: e[0].update(path=e[0]["path"].with_name("a2.zip"), filename="a2.zip"),
        )
        assert [p.name for p in base["result"]] == ["a", "b"] and [p.name for p in over["result"]] == [
            "a2",
            "b",
        ]
    elif field == "artifacts.sha256":
        over = _fetch(tmp_path, "over", _entry0(sha256="0" * 64))
        assert "SHA-256" in over["error"]
    elif field == "artifacts.size":
        over = _fetch(tmp_path, "over", lambda s, e, _ledger: e[0].update(size=e[0]["size"] + 1))
        assert "mismatch" in over["error"]
    elif field == "artifacts.revision":
        over = _fetch(tmp_path, "over", _entry0(revision="b" * 40))
        revisions = [
            json.loads((run["result"][0] / ".aesthetic-artifact.json").read_text(encoding="utf-8"))[
                "revision"
            ]
            for run in (base, over)
        ]
        assert revisions == ["a" * 40, "b" * 40]
    elif field == "artifacts.filename":
        over = _fetch(tmp_path, "over", _entry0(filename="other.zip"))
        assert "target" in over["error"]
    else:
        over = _fetch(tmp_path, "over", _entry0(category="model"))
        assert "only dataset" in over["error"]


# ---- validation-only fields ----------------------------------------------------------------------------


def _load(tmp_path: Path, data: dict[str, Any]) -> dict[str, Any]:
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return load_profile(path, tmp_path)


def test_state_models_and_evidence_paths_bound_the_other_paths(tmp_path: Path) -> None:
    assert (
        _load(tmp_path, _ready_profile())["paths"]["state"] == (tmp_path / "data/aesthetic/state").resolve()
    )
    moved = _ready_profile()
    moved["paths"]["state"] = "data/aesthetic/other"
    with pytest.raises(ValueError, match="under paths.state"):
        _load(tmp_path, moved)
    for key in (
        "embedding_table",
        "head_artifact",
        "score_table",
        "dataset_table",
        "embedding_shards",
        "score_shards",
    ):
        moved["paths"][key] = moved["paths"][key].replace("state/", "other/")
    moved["qjudger"]["ledger"] = "data/aesthetic/other/qjudger-calls.json"
    for key in ("choice_scores_artifact", "work_dir"):
        moved["vlm"][key] = moved["vlm"][key].replace("state/", "other/")
    assert _load(tmp_path, moved)["paths"]["state"] == (tmp_path / "data/aesthetic/other").resolve()
    models = _ready_profile()
    models["paths"]["models"] = "models/other"
    with pytest.raises(ValueError, match="storage root"):
        _load(tmp_path, models)
    evidence = _ready_profile()
    evidence["paths"]["evidence_report"] = "evidence/other/report.json"
    with pytest.raises(ValueError, match="evidence"):
        _load(tmp_path, evidence)


def test_models_lists_must_match_the_selected_candidate(tmp_path: Path) -> None:
    def build(candidate: int) -> dict[str, Any]:
        data = _ready_profile()
        head = dict(data["artifacts"][1], id="head", path="models/aesthetic/head/x.bin")
        data["artifacts"].append(head)
        if candidate == 2:
            data["embedding"].update(tower_kind="clip", artifact_ids=["laion"])
            data["models"]["laion"] = ["laion", "head"]
        elif candidate == 3:
            data["models"]["v25"] = ["siglip2", "head"]
        data["scoring"].update(candidate=candidate, head_artifact_id=None if candidate == 1 else "head")
        return data

    for candidate, key in ((1, "siglip2"), (2, "laion"), (3, "v25")):
        assert _load(tmp_path, build(candidate))["scoring"]["candidate"] == candidate
        changed = build(candidate)
        changed["models"][key] = [*changed["models"][key], "v25" if key != "v25" else "laion"]
        with pytest.raises(ValueError, match="bindings"):
            _load(tmp_path, changed)


# ---- value refusals for every remaining field ----------------------------------------------------------


def _set_path(data: dict[str, Any], dotted: str, value: Any) -> None:
    section, *middle, key = dotted.split(".")
    target = data["artifacts"][0] if section == "artifacts" else data[section]
    for name in middle:  # `vlm.fit.min_items`: one nested object
        target = target[name]
    target[key] = value


_PATHS = (
    "images",
    "models",
    "cache",
    "state",
    "download_ledger",
    "embedding_table",
    "head_artifact",
    "score_table",
    "evidence_report",
    "dataset_table",
    "embedding_shards",
    "score_shards",
)
_BAD: list[tuple[str, Any]] = [
    *[(f"paths.{key}", "/absolute/elsewhere") for key in _PATHS],
    ("download.budget_bytes", 0),
    ("download.budget_bytes", 20_000_000_001),
    ("download.extract_budget_bytes", 0),
    ("download.workers", 0),
    ("download.timeout_seconds", 0),
    ("download.chunk_bytes", 0),
    ("download.retries", -1),
    ("head.seed", -1),
    ("head.epochs", 0),
    ("head.learning_rate", 0),
    ("head.batch_size", 0),
    ("runtime.device", "tpu"),
    ("runtime.precision", "int8"),
    ("runtime.batch_size", 0),
    ("runtime.decode_workers", 0),
    ("runtime.shard_size", 0),
    ("runtime.vram_budget_bytes", 0),
    ("runtime.max_image_pixels", 0),
    ("embedding.tower_kind", "other"),
    ("embedding.artifact_ids", ["unknown"]),
    ("scoring.candidate", 9),
    ("scoring.head_artifact_id", "siglip2"),
    ("scoring.leak", "maybe"),
    ("scoring.leak_source", "deploy_required"),
    ("scoring.pipeline_profile", "/absolute/elsewhere"),
    ("scoring.pipeline_role", ""),
    ("scoring.run_id", ""),
    ("vlm.endpoint", "ftp://host/x"),
    ("vlm.model", "deploy_required"),
    ("vlm.prompt", ""),
    ("vlm.timeout_seconds", 0),
    ("vlm.concurrency", 0),
    ("vlm.retries", -1),
    ("vlm.call_budget", 0),
    ("vlm.max_tokens", 0),
    ("vlm.structured_max_tokens", 0),
    ("vlm.temperature", -1),
    ("vlm.top_k", 0),
    ("vlm.seed", -1),
    ("vlm.thinking", True),
    ("vlm.score_key", ""),
    ("vlm.fallback_prompt", ""),
    ("vlm.provider", "other"),
    ("vlm.mode", "other"),
    ("vlm.endpoint", "http://host.example/v1"),
    ("vlm.prompt_id", ""),
    ("vlm.swap_prompt", ""),
    ("vlm.swap_fallback_prompt", "deploy_required"),
    ("vlm.image_max_side", 0),
    ("vlm.choice_letters", ["A"]),
    ("vlm.choice_letters", ["A", "A"]),
    ("vlm.choice_letters", ["A", " B"]),
    ("vlm.choice_scores_artifact", "data/elsewhere/x.parquet"),
    ("vlm.work_dir", "/absolute/x"),
    ("vlm.work_dir", "data/aesthetic/state/vlm-choice-scores.parquet"),
    ("vlm.fit.lambda_grid", []),
    ("vlm.fit.lambda_grid", [1.0, 0.5]),
    ("vlm.fit.lambda_grid", [0]),
    ("vlm.fit.min_items", 1),
    ("vlm.sample.fit_items", 0),
    ("vlm.sample.tune_items", 29),
    ("vlm.sample.test_items", 0),
    ("vlm.sample.seed", -1),
    ("vlm.sample.strata", 0),
    ("vlm.smoke_items", 0),
    ("vlm.smoke_items", 141),
    ("vlm.retry_reserve", -1),
    ("vlm.rejection_stop_after", 0),
    ("vlm.swap_items", -1),
    ("vlm.swap_items", 151),
    ("vlm.time_budget_seconds", 0),
    ("vlm.call_budget", 424),
    ("metrics.human_low_cut", "fit_from_gt"),
    ("metrics.flag_cut", "fit_from_gt"),
    ("models.siglip2", []),
    ("models.laion", ["unknown"]),
    ("models.v25", ["v25", "v25"]),
    ("artifacts.id", ""),
    ("artifacts.revision", "short"),
    ("artifacts.filename", "a/b"),
    ("artifacts.size", 0),
    ("artifacts.sha256", "XYZ"),
    ("artifacts.url", "http://insecure.example/x"),
    ("artifacts.category", "other"),
    ("artifacts.path", "/absolute/elsewhere"),
]


@pytest.mark.parametrize(("field", "value"), _BAD, ids=[f"{f}={v!r}"[:60] for f, v in _BAD])
def test_remaining_fields_refuse_invalid_values(tmp_path: Path, field: str, value: Any) -> None:
    assert _load(tmp_path, _ready_profile())
    data = _ready_profile()
    _set_path(data, field, value)
    with pytest.raises(ValueError):
        _load(tmp_path, data)
