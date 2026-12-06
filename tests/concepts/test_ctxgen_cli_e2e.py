"""T-CTXGEN end to end through `python -m curation`: the REAL S0/S1 decode, the REAL S2 pass with the labelled model
doubles of `tests/concepts/c_helpers.py` (never live evidence of a model), the REAL `concept_context` stage and the REAL
`context-export` mode, against the loopback OpenAI-compatible VLM double of `tests/vlm/doubles.py` (a LABELLED TEST
DOUBLE). Only the stages after S2 that this feature does not touch (S3 scoring, S4, S5) are the labelled doubles of
`tests/cli/cli_doubles.py`. The S3 reading of a generated text and the S8/S9 `generated_tags` column have their own tests
(`test_ctxgen_stage.py`, `tests/decision/test_s8_policy.py`, `tests/export/test_s9_*.py`)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cli"))

from c_helpers import factory_for, idle_probe, tinted_jpeg  # noqa: E402
from cli_doubles import Calls, make_runners  # noqa: E402
from cli_helpers import write_child, write_ready  # noqa: E402
from curation.cli import main  # noqa: E402
from curation.cli.compose import default_runners, run_context_stage  # noqa: E402
from curation.concepts.context import export_concept_context  # noqa: E402
from curation.gpu_pass import run_gpu_pass  # noqa: E402
from curation.profile import load_profile, thaw  # noqa: E402
from doubles import Received, Reply, openai_reply  # noqa: E402
from gp_doubles import FaultPlan  # noqa: E402
from gp_helpers import ThreadLauncher  # noqa: E402
from profile_helpers import make_root  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
ARTIFACTS = ("prompts/concept_context_v0.md", "contracts/schemas/concept_context.v0.schema.json")
DOUBLE_DIMS = {
    "siglip2-so400m": 16,
    "siglip2-so400m-text": 16,
    "sscd-disc-mixup": 8,
}  # test-only vector widths
NAME = "infor.txt"  # `input.folder_mode.concept_text_file.names[0]` of the shipped smoke profile
TEXT = b"Dragon fruit|pitaya\nA pink fruit.\n"  # keyword separator `|`, then the description (the text-file format)


def _reply(rec: Received) -> Reply:
    body = {"keywords": ["Dragon fruit", "pitaya"], "description": "A pink fruit.", "language": "English"}
    return Reply(200, openai_reply(None, content=json.dumps(body)))


def _write_images(root: Path, *, seed: int = 0) -> None:
    for folder, tint in (("qx7", (60, 90, 200)), ("qz9", (200, 90, 60))):
        (root / "in" / folder).mkdir(parents=True, exist_ok=True)
        for i in range(2):
            color = (tint[0] + 30 * i, tint[1], tint[2])
            (root / "in" / folder / f"{i}.jpg").write_bytes(tinted_jpeg(color, 600 + i + seed))


@pytest.fixture
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = make_root(tmp_path_factory.mktemp("c") / "p")
    for rel in ARTIFACTS:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, root / rel)
    _write_images(root)
    return root


def _tiny_models(root: Path) -> dict[str, Any]:
    """Overrides that give every model of the smoke profile one tiny local file with its own size and hash, so the real
    S2 artifact check passes without a download or a real weight (the adapters are labelled doubles)."""
    probe = load_profile(write_child(root, {}, "_models.yaml"), project_root=root)
    over: dict[str, Any] = {}
    for model_id, entry in thaw(probe.values)["models"].items():
        if entry.get("output_dim") and model_id in DOUBLE_DIMS:
            over[f"models.{model_id}.output_dim"] = DOUBLE_DIMS[model_id]  # the width of the double's vectors
        if not entry.get("files"):
            continue
        folder = entry.get("path") or f"models/{model_id}"  # `path: null` -> `<models_dir>/<id>`
        files = []
        for item in entry["files"]:
            data = f"tiny {item['path']}".encode()  # by file name: two models may share one folder
            target = root / folder / item["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            files.append(
                {"path": item["path"], "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            )
        over[f"models.{model_id}.files"] = files
        if str(entry.get("revision", "")).startswith("sha256:"):
            over[f"models.{model_id}.revision"] = "sha256:" + files[0]["sha256"]
    return over


def _profile(root: Path, url: str, name: str, **over: Any) -> Path:
    values: dict[str, Any] = {
        **_tiny_models(root),
        # The labelled S2 doubles (`c_helpers.factory_for`) exist for the SigLIP 2 adapters only, so this test selects
        # SigLIP 2 the way `configs/curation.dev.siglip.example.yaml` does (Clipstral is the dev default since decision 722).
        "embedding.main_model.chosen": "siglip2-so400m",
        "embedding.concept_queries": ["name", "name_and_description"],
        "embedding.query_pooling": "mean",
        "embedding.query_instruction": None,
        "concepts.text_model": "siglip2-so400m-text",
        "concepts.query_text.lowercase": True,
        "runtime.shard_size": 4,
        "runtime.cpu_workers": 1,
        "integrity.min_side_px": 8,
        # the labelled adapter doubles know neither the detector classes nor the checkpoint's watermark label
        "gpu_pass.heads.nudenet.enabled": False,
        "gpu_pass.heads.text_area_ratio.enabled": False,
        "gpu_pass.heads.watermark_p.positive_label": "watermark",
        "input.folder_mode.create_context.enabled": True,
        "vlm.backends.main.base_urls": [url.rstrip("/") + "/v1"],
        "vlm.budget_calls.main": 50,
    }
    values.update(over)
    return write_ready(root, values, name)


def _runners(root: Path, calls: Calls) -> Any:
    """Real decode, S2 (labelled doubles of the model adapters), `concept_context` and `context-export`."""
    real = default_runners()
    plan = FaultPlan(str(root / "gp-log"))
    (root / "gp-log").mkdir(exist_ok=True)

    def gpu_pass(store: Any, gpu: Any, *, run_id: str, reference_rules: Any = None) -> Any:
        calls.hit("gpu_pass", (), {})
        return run_gpu_pass(
            store,
            gpu,
            run_id=run_id,
            adapter_factory=factory_for(plan),
            launcher=ThreadLauncher(),
            probe=idle_probe(),
            sleep=lambda s: None,
            reference_rules=reference_rules,
        )

    return make_runners(
        calls,
        decode=real.decode,
        gpu_pass=gpu_pass,
        concept_context=run_context_stage,
        context_export=export_concept_context,
    )


def _run(mode: str, profile: Path, root: Path, runners: Any) -> int:
    return main(
        [mode, "--profile", str(profile), "--project-root", str(root), "--run-id", "r1"], runners=runners
    )


def _export_file(root: Path, folder: str) -> Path:
    return root / "data" / "context-export" / "crawl" / folder / NAME


def test_generate_rerun_recompute_export_and_in_place_through_the_command(
    project: Path, make_double: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    double = make_double(_reply)
    calls = Calls()
    runners = _runners(project, calls)
    profile = _profile(project, double.url, "a.yaml")

    # 1. generate: 2 folders without any text, one request each, one `generated` concept per folder
    code = _run("score", profile, project, runners)
    out = capsys.readouterr().out
    assert code == 4, out  # the labelled S4/S5 doubles report their unfitted phases `not_run`
    assert "S3 concept_context: done: 2 generated, 0 failed" in out and double.count == 2
    assert "role context_writer: backend main (no backend set: vlm.backends.main, decision 327)" in out
    assert (
        "qx7: generated from 2 folder image(s), language 'English'" in out
        and "prompt concept_context_v0" in out
    )
    # S2 (real, labelled adapters) before the context step before S3 (the report lines come in run order)
    assert out.index("S2 gpu_pass:") < out.index("S3 concept_context:") < out.index("S3 concepts:")

    # 2. rerun: zero calls
    assert _run("score", profile, project, runners) == 4
    assert "S3 concept_context: resumed" in capsys.readouterr().out and double.count == 2

    # 3. a changed sampling value recomputes every folder; a changed image only its own folder
    hot = _profile(project, double.url, "b.yaml", **{"vlm.roles.context_writer.sampling.temperature": 0.7})
    assert _run("score", hot, project, runners) == 4
    assert double.count == 4
    capsys.readouterr()
    (project / "in" / "qx7" / "0.jpg").write_bytes(tinted_jpeg((10, 200, 10), 777))
    assert _run("score", hot, project, runners) == 4
    assert double.count == 5, "one changed image of one folder must pay one call"
    capsys.readouterr()

    # 4. context-export (mirror): the input root stays untouched
    assert _run("context-export", hot, project, runners) == 0
    assert "export: 2 written" in capsys.readouterr().out
    assert _export_file(project, "qx7").read_bytes() == TEXT == _export_file(project, "qz9").read_bytes()
    assert not (project / "in" / "qx7" / NAME).exists()
    assert _run("context-export", hot, project, runners) == 0
    assert "export: 0 written, 2 unchanged" in capsys.readouterr().out

    # 5. in place: a link on the path is refused (a junction on Windows), nothing is written through it
    place = _profile(
        project,
        double.url,
        "c.yaml",
        **{
            "vlm.roles.context_writer.sampling.temperature": 0.7,  # the values the stored texts were made with
            "input.folder_mode.create_context.output": "in_place",
        },
    )
    moved = project / "in" / "moved-qx7"
    shutil.move(str(project / "in" / "qx7"), str(moved))
    link = project / "in" / "qx7"
    try:
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(moved), str(link))  # no privilege needed, unlike a symlink
        else:
            os.symlink(moved, link, target_is_directory=True)
    except OSError as exc:  # pragma: no cover - a platform without links
        pytest.skip(f"cannot create a link here: {exc}")
    assert _run("context-export", place, project, runners) == 4  # a refused target counts as `not_run`
    out = capsys.readouterr().out
    assert f"refused (a link or junction on the path): crawl/qx7/{NAME}" in out
    assert not (moved / NAME).exists()
    if sys.platform == "win32":
        os.rmdir(link)  # a junction: removes the reparse point only
    else:
        os.unlink(link)  # a symbolic link to a directory is not a directory for rmdir
    shutil.move(str(moved), str(link))

    # 6. in place: an existing file is never overwritten, the other folder is written; the user's file gives qz9's
    # concept now, so its stored text is superseded, never written (fix round 1, F1)
    (project / "in" / "qz9" / NAME).write_bytes(b"Mine\n")
    assert _run("context-export", place, project, runners) == 0
    out = capsys.readouterr().out
    assert "in_place: 1 written, 0 unchanged, 0 skipped, 0 refused" in out
    assert (
        f"superseded (a text file or mapping-CSV row gives this concept now; not written): crawl/qz9/{NAME}"
        in out
    )
    assert (project / "in" / "qz9" / NAME).read_bytes() == b"Mine\n"
    assert (project / "in" / "qx7" / NAME).read_bytes() == TEXT
    assert double.count == 5

    # 7. disabled: no step, no mode
    off = _profile(project, double.url, "d.yaml", **{"input.folder_mode.create_context.enabled": False})
    assert _run("context-export", off, project, runners) == 1
    assert "create_context.enabled is false" in capsys.readouterr().err
