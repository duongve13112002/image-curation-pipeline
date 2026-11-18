"""T-CTXGEN wiring through the command: `python -m curation score` with `create_context.enabled` builds the role's
client settings, runs `concept_context` after S2 and before S3 and prints its report (decision 327 line); `context-export`
is its own mode. Every stage is a labelled double of `tests/cli/cli_doubles.py`; the loopback VLM double must receive
nothing. Disabled, the chain has no `concept_context` step and `context-export` is refused."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cli"))

from c_helpers import tinted_jpeg  # noqa: E402
from cli_doubles import Calls, make_runners  # noqa: E402
from cli_helpers import write_ready  # noqa: E402
from curation.cli import main  # noqa: E402
from doubles import Received, Reply, openai_reply  # noqa: E402
from profile_helpers import make_root  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
ARTIFACTS = ("prompts/concept_context_v0.md", "contracts/schemas/concept_context.v0.schema.json")


def _reply(rec: Received) -> Reply:
    body = {"keywords": ["Dragon fruit", "pitaya"], "description": "A pink fruit.", "language": "English"}
    return Reply(200, openai_reply(None, content=json.dumps(body)))


@pytest.fixture
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = make_root(tmp_path_factory.mktemp("c") / "p")
    for rel in ARTIFACTS:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, root / rel)
    for i in range(2):
        (root / "in" / "qx7").mkdir(parents=True, exist_ok=True)
        (root / "in" / "qx7" / f"{i}.jpg").write_bytes(tinted_jpeg((40 * i + 60, 90, 200), 600 + i))
    return root


def _profile(root: Path, url: str, enabled: bool) -> Path:
    over: dict[str, Any] = {
        "runtime.shard_size": 4,
        "runtime.cpu_workers": 1,
        "integrity.min_side_px": 8,
        "input.folder_mode.create_context.enabled": enabled,
        "vlm.backends.main.base_urls": [url.rstrip("/") + "/v1"],
        "vlm.budget_calls.main": 10,
    }
    # the smoke profile with its sentinels filled (the VLM client reads `vlm.image_resample`, still `design_required`)
    return write_ready(root, over, "ctx.yaml")


def _argv(mode: str, profile: Path, root: Path) -> list[str]:
    return [mode, "--profile", str(profile), "--project-root", str(root), "--run-id", "r1"]


def test_score_runs_concept_context_before_s3_resumes_with_zero_calls_and_context_export_mirrors(
    project: Path, make_double: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    double = make_double(_reply)
    profile = _profile(project, double.url, True)
    calls = Calls()
    # WIRING ONLY (turn 3): the real `concept_context` needs a current S2, which the labelled S2 double does not
    # commit; the real stage is covered by tests/concepts/test_ctxgen_stage.py. The end-to-end CLI run is still open.
    runners = make_runners(calls)
    code = main(_argv("score", profile, project), runners=runners)
    captured = capsys.readouterr()
    out = captured.out
    # exit 4: the labelled S4/S5 doubles report their unfitted phases `not_run`, as the shipped smoke profile does
    assert code == 4, captured.err + out
    assert "S3 concept_context: done: 1 generated, 0 failed" in out
    # decision 327: the defaulted role is named in the run report
    assert "role context_writer: backend main (no backend set: vlm.backends.main, decision 327)" in out
    names = [name for name, _, _ in calls.log]
    assert names.index("gpu_pass") < names.index("concept_context") < names.index("concepts")
    assert out.index("S3 concept_context:") < out.index("S3 concepts:") and double.count == 0

    calls.resumed = True
    assert main(_argv("score", profile, project), runners=runners) == 4
    assert "S3 concept_context: resumed" in capsys.readouterr().out

    calls.resumed = False
    assert main(_argv("context-export", profile, project), runners=runners) == 0
    assert "concept_context export: done: export: 1 written" in capsys.readouterr().out


def test_disabled_score_has_no_concept_context_step_and_context_export_is_refused(
    project: Path, make_double: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    double = make_double(_reply)
    profile = _profile(project, double.url, False)
    calls = Calls()
    runners = make_runners(calls)
    # exit 4, as above: the labelled S4/S5 doubles report their unfitted phases `not_run`
    assert main(_argv("score", profile, project), runners=runners) == 4
    out = capsys.readouterr().out
    assert "concept_context" not in out and double.count == 0
    assert "concept_context" not in [name for name, _, _ in calls.log]
    assert main(_argv("context-export", profile, project), runners=runners) == 1
    assert "create_context.enabled is false" in capsys.readouterr().err
