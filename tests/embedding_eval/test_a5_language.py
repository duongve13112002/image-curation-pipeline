"""Contract tests for evaluation-only language labels."""

import hashlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from test_a4_compare import make_arm, make_key, values

from curation.embedding_eval import BakeoffSettings
from curation.embedding_eval.language import LanguageSettings, evaluate, label_keyword, parse_label


@settings(derandomize=True)
@given(st.text(min_size=1))
def test_label_round_trip(language: str) -> None:
    assert parse_label("__label__" + language, {language}) == language


def test_label_refuses_missing_prefix_and_unconfigured_language() -> None:
    with pytest.raises(ValueError):
        parse_label("vi", {"vi"})
    with pytest.raises(ValueError):
        parse_label("__label__en", {"vi"})
    with pytest.raises(ValueError):
        parse_label("__label__", {""})


def test_settings_identity_and_labelled_fasttext_double(tmp_path: Path) -> None:
    model = tmp_path / "weights.bin"
    model.write_bytes(b"fixture")
    values = {
        "model_path": "weights.bin",
        "model_size": 7,
        "model_sha256": hashlib.sha256(b"fixture").hexdigest(),
        "labels": ["vi", "en"],
        "min_probability": 0.8,
        "probability_evidence": "evidence/fit.md",
    }
    configured = LanguageSettings.from_values(values)
    assert configured.verified_model(tmp_path) == model.resolve()

    class FastTextDouble:
        def predict(self, text: str, k: int, threshold: float, errors: str) -> list[tuple[float, str]]:
            assert (text, k, threshold, errors) == ("xin chào\n", 1, 0.0, "strict")
            return [(0.7, "__label__vi")]

    assert label_keyword(FastTextDouble(), "xin chào", configured) == ("vi", 0.7, True)
    values["min_probability"] = 0.6
    assert label_keyword(FastTextDouble(), "xin chào", LanguageSettings.from_values(values))[2] is False
    values["min_probability"] = "fit_from_gt"
    with pytest.raises(ValueError):
        LanguageSettings.from_values(values)
    values["min_probability"] = 0.6
    values["model_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="SHA-256"):
        LanguageSettings.from_values(values).verified_model(tmp_path)


@pytest.mark.parametrize("key", ["model_path", "model_size", "model_sha256", "labels", "min_probability"])
def test_every_language_setting_is_required(key: str) -> None:
    supplied = {
        "model_path": "models/test.bin",
        "model_size": 10,
        "model_sha256": "a" * 64,
        "labels": ["vi"],
        "min_probability": 0.7,
        "probability_evidence": "evidence/fit.md",
    }
    del supplied[key]
    with pytest.raises(ValueError, match=key):
        LanguageSettings.from_values(supplied)


def test_model_labels_and_no_cutoff_are_explicit() -> None:
    supplied = {
        "model_path": "models/test.bin",
        "model_size": 10,
        "model_sha256": "a" * 64,
        "labels": "model",
        "min_probability": None,
        "probability_evidence": None,
    }
    configured = LanguageSettings.from_values(supplied)
    assert configured.labels == "model" and configured.min_probability is None
    supplied["min_probability"] = 0.7
    assert LanguageSettings.from_values(supplied).min_probability == 0.7
    del supplied["probability_evidence"]
    assert LanguageSettings.from_values(supplied).min_probability == 0.7
    supplied["min_probability"] = None
    supplied["labels"] = "invalid"
    with pytest.raises(ValueError, match="labels"):
        LanguageSettings.from_values(supplied)


def test_no_cutoff_keeps_raw_model_score_above_one() -> None:
    class FastTextDouble:
        def predict(self, text: str, k: int, threshold: float, errors: str) -> list[tuple[float, str]]:
            return [(1.000068, "__label__vi")]

    configured = LanguageSettings("unused", 1, "a" * 64, frozenset({"vi"}), None)
    assert label_keyword(FastTextDouble(), "xin", configured) == ("vi", 1.000068, None)


def test_model_path_outside_root_is_refused(tmp_path: Path) -> None:
    settings = LanguageSettings("../outside", 1, "0" * 64, frozenset({"vi"}), 0.7)
    with pytest.raises(ValueError, match="outside"):
        settings.verified_model(tmp_path)


def test_optional_evidence_must_be_an_existing_file_inside_root(tmp_path: Path) -> None:
    (tmp_path / "fit.md").write_text("metadata", encoding="utf-8")
    settings = LanguageSettings("unused", 1, "a" * 64, frozenset({"vi"}), 0.7, "fit.md")
    settings.verify_evidence(tmp_path)
    for path in ("missing.md", "../outside.md"):
        bad = LanguageSettings("unused", 1, "a" * 64, frozenset({"vi"}), 0.7, path)
        with pytest.raises(ValueError, match="probability_evidence"):
            bad.verify_evidence(tmp_path)


@pytest.mark.parametrize("minimum", [0, 1, -0.1, 1.1, float("nan"), float("inf"), True, "fit_from_gt"])
def test_invalid_cutoff_is_refused(minimum: object) -> None:
    supplied = {
        "model_path": "model",
        "model_size": 1,
        "model_sha256": "a" * 64,
        "labels": ["en"],
        "min_probability": minimum,
    }
    with pytest.raises(ValueError, match="min_probability"):
        LanguageSettings.from_values(supplied)


def test_language_metrics_use_gold_keywords_and_split_groups(tmp_path: Path) -> None:
    arm = make_arm("arm", "model", 0.0, 1, n_per=2)
    key = make_key(n_per=2)
    pq.write_table(
        pa.Table.from_pylist([{"scenario_id": "s", "kind": "gold_baseline", "skipped_reason": None}]),
        tmp_path / "ground_truth_scenarios.parquet",
    )
    rows = [
        {
            "scenario_id": "s",
            "occurrence_id": {"relative_path": path},
            "source_occurrence_id": {"relative_path": path},
            "label_certainty": "gold_exact",
            "expected_tags": ["kw" + row.folder[1:]],
            "split": row.split,
            "split_group": row.group,
        }
        for path, row in key.items()
    ]
    shared = next(row for row in rows if row["expected_tags"] == ["kw0"])
    shared["expected_tags"] = ["Kw0", "unencoded"]
    rows.append(
        {
            "scenario_id": "s",
            "occurrence_id": {"relative_path": "extra/image.jpg"},
            "source_occurrence_id": {"relative_path": "extra/image.jpg"},
            "label_certainty": "gold_exact",
            "expected_tags": ["uncovered"],
            "split": "dev",
            "split_group": "extra",
        }
    )
    pq.write_table(pa.Table.from_pylist(rows), tmp_path / "labels_gt.parquet")

    class FastTextDouble:
        def predict(self, text: str, k: int, threshold: float, errors: str) -> list[tuple[float, str]]:
            label = {"kw0\n": "vi", "kw1\n": "vi", "unencoded\n": "de"}.get(text.casefold(), "en")
            return [(0.8, "__label__" + label)]

    configured = LanguageSettings("unused", 1, "0" * 64, frozenset({"vi", "en", "de"}), 0.9)
    table, metrics = evaluate(
        tmp_path, [arm], BakeoffSettings.from_values(values()), configured, FastTextDouble()
    )
    assert len(table) == 7 and all(row["low_confidence"] for row in table)
    assert {row["keyword"] for row in table if row["arm_covered"]} == {"Kw0", "kw0", "kw1", "kw2", "kw3"}
    assert {row["keyword"] for row in table if not row["arm_covered"]} == {"uncovered", "unencoded"}
    assert {row["language"] for row in metrics} == {"vi", "en"}
    cell = next(r for r in metrics if r["language"] == "vi" and r["split"] == "dev" and r["k"] == 1)
    assert (cell["n"], cell["groups"], cell["rate"], cell["low"], cell["high"]) == (4, 2, 1, 1, 1)
    missing = next(r for r in metrics if r["language"] == "vi" and r["split"] == "test" and r["k"] == 1)
    assert (missing["n"], missing["rate"], missing["low"], missing["high"]) == (0, None, None, None)


@pytest.mark.parametrize("option", ["--key-dir", "--arm"])
def test_cli_rejects_inputs_outside_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, option: str
) -> None:
    from curation.embedding_eval.language_cli import main

    inside = tmp_path / "inside"
    args = {"--key-dir": inside, "--arm": inside}
    args[option] = tmp_path.parent / "outside"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "a5",
            "--project-root",
            str(tmp_path),
            "--profile",
            str(inside),
            "--key-dir",
            str(args["--key-dir"]),
            "--arm",
            str(args["--arm"]),
            "--out",
            str(inside),
        ],
    )
    with pytest.raises(ValueError, match="outside the project root"):
        main()


def test_cli_refuses_the_example_profiles_unresolved_model_pins(monkeypatch: pytest.MonkeyPatch) -> None:
    from curation.embedding_eval import language_cli

    root = Path(__file__).resolve().parents[2]
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "a5",
            "--project-root",
            str(root),
            "--profile",
            "configs/curation.example.yaml",
            "--key-dir",
            str(root),
            "--arm",
            str(root),
            "--out",
            str(root / ".tmp"),
        ],
    )

    def unexpected_model_import(name: str) -> None:
        pytest.fail(f"model import before pin validation: {name}")

    monkeypatch.setattr(language_cli, "importlib", SimpleNamespace(import_module=unexpected_model_import))
    with pytest.raises(ValueError, match=r"language\.model_path must name a model file"):
        language_cli.main()


@pytest.mark.parametrize(
    ("minimum", "expected"), [(None, "no cutoff"), (0.7, "cutoff user-set, not fitted: 0.7")]
)
def test_cli_accepts_contained_key_and_arm_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, minimum: float | None, expected: str
) -> None:
    from curation.embedding_eval import language_cli

    key = tmp_path / "gold"
    arms = [tmp_path / "arm1", tmp_path / "arm2"]
    seen = []
    settings = SimpleNamespace(
        labels=frozenset({"en"}),
        model_sha256="a" * 64,
        min_probability=minimum,
        verify_evidence=lambda root: None,
        verified_model=lambda root: root / "model",
    )
    bake = SimpleNamespace(resamples=1, seed=1, confidence=0.9)
    monkeypatch.setattr(language_cli.LanguageSettings, "from_values", lambda values: settings)
    monkeypatch.setattr(language_cli.BakeoffSettings, "from_config", lambda config: bake)
    monkeypatch.setattr(
        language_cli.importlib,
        "import_module",
        lambda name: SimpleNamespace(load_model=lambda path: SimpleNamespace(f=object())),
    )
    monkeypatch.setattr(language_cli, "load_arm", lambda path: seen.append(path) or path)

    def evaluate(
        key_dir: Path, loaded: list[Path], *args: object
    ) -> tuple[list[dict[str, object]], list[object]]:
        assert key_dir == key.resolve() and loaded == [p.resolve() for p in arms]
        return [
            {
                "keyword": "word",
                "language": "en",
                "probability": 0.8,
                "low_confidence": None,
                "arm_covered": True,
            }
        ], []

    monkeypatch.setattr(language_cli, "evaluate", evaluate)
    monkeypatch.setattr(language_cli, "thaw", lambda values: {"embedding": {"bakeoff": {"language": {}}}})
    monkeypatch.setattr(language_cli, "load_profile", lambda *a, **kw: SimpleNamespace(values={}))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "a5",
            "--project-root",
            str(tmp_path),
            "--profile",
            str(tmp_path / "profile"),
            "--key-dir",
            str(key),
            "--arm",
            str(arms[0]),
            "--arm",
            str(arms[1]),
            "--out",
            str(tmp_path / "out"),
        ],
    )
    language_cli.main()
    assert seen == [p.resolve() for p in arms]
    assert expected in (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
