"""Synthetic local heads and labelled VLM/Q-Judger client doubles."""

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

pytest.importorskip("torch")  # absent from the CPU CI profile
import torch
from PIL import Image

from curation.vlm.secret import Secret
from experiments.aesthetic.bounded import stop_server
from experiments.aesthetic.laion_head import LaionHead
from experiments.aesthetic.qjudger_client import JudgeResult, QJudgerClient
from experiments.aesthetic.score_cli import score_profile
from experiments.aesthetic.v25_head import V25Head
from experiments.aesthetic.vlm_fit import ScoreKey
from experiments.aesthetic.vlm_pipeline import PipelineVlm


# float64 is the legacy table of candidates 1-3; float16 is the default stored dtype (decision 333).
@pytest.mark.parametrize("value_type", [pa.float64(), pa.float32(), pa.float16()], ids=str)
@pytest.mark.parametrize("candidate", [2, 3, 4, 5])
def test_score_candidates_with_synthetic_heads_and_labelled_doubles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, candidate: int, value_type: pa.DataType
) -> None:
    model_dir, image_root, state = tmp_path / "model", tmp_path / "images", tmp_path / "state"
    for directory in (model_dir, image_root, state):
        directory.mkdir()
    source, embeddings, profile_path = (
        state / "dataset.parquet",
        state / "emb.parquet",
        tmp_path / "profile.json",
    )
    profile_path.write_text("{}", encoding="utf-8")
    rows = []
    for index in range(2):
        name = f"{index}.png"
        Image.new("RGB", (4, 4)).save(image_root / name)
        rows.append(
            {
                "identity": name,
                "relative_path": name,
                "score": float(index),
                "split": "test",
                "group": "label",
            }
        )
    pq.write_table(pa.Table.from_pylist(rows), source)
    width = 1152 if candidate == 3 else 8
    pq.write_table(
        pa.Table.from_pylist(
            [{"identity": row["identity"], "embedding": [1.0] * width} for row in rows],
            schema=pa.schema([("identity", pa.string()), ("embedding", pa.list_(value_type))]),
        ),
        embeddings,
    )
    artifact = model_dir / "head.pth"
    model = V25Head() if candidate == 3 else LaionHead(width)
    torch.save(model.state_dict(), artifact)
    entry = {
        "category": "model",
        "id": "head",
        "path": artifact,
        "filename": artifact.name,
        "size": artifact.stat().st_size,
        "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
        "revision": "a" * 40,
    }
    pipeline = tmp_path / "pipeline.yaml"
    pipeline.write_text("fixture", encoding="utf-8")
    profile: dict[str, Any] = {
        "paths": {
            "dataset_table": source,
            "embedding_table": embeddings,
            "images": image_root,
            "score_shards": state / "shards",
            "score_table": state / "score.parquet",
        },
        "runtime": {
            "device": "cpu",
            "shard_size": 1,
            "decode_workers": 2,
            "max_image_pixels": 1000,
            "vram_budget_bytes": 4096,
            "batch_size": 1,
        },
        "download": {"chunk_bytes": 128},
        "artifacts": [entry],
        "scoring": {
            "candidate": candidate,
            "embedding_table_sha256": None,
            "head_artifact_id": "head",
            "leak": "unknown",
            "leak_source": "fixture",
            "pipeline_profile": pipeline,
            "pipeline_role": "scorer",
        },
        "vlm": {
            "mode": "generate",
            "prompt": "judge",
            "score_key": "score",
            "fallback_prompt": "choose",
            "choice_letters": ["A"],
            "choice_scores_artifact": state / "vlm.parquet",
            "work_dir": state / "vlm-work",
            "rejection_stop_after": 5,
            "time_budget_seconds": 3600.0,
            "sample": {"fit_items": 1, "tune_items": 1, "test_items": 2, "seed": 0, "strata": 1},
        },
    }
    pipeline_double = ScoreKey(("A",), "openai_compatible", "m", "p0", "p" * 64, "0" * 64, None)
    monkeypatch.setattr("experiments.aesthetic.score_cli.embed_profile", lambda *args: embeddings)

    class VlmDouble:
        def run(self, requests: Any) -> list[Any]:
            return [
                SimpleNamespace(
                    request_id=request.request_id,
                    error=None,
                    result=SimpleNamespace(status="ok", parsed={"score": 3.0}, structured=None),
                )
                for request in requests
            ]

    class JudgeDouble:
        def score(self, images: Any) -> dict[str, JudgeResult]:
            return {key: JudgeResult(4.0, False, (), 1) for key in images}

    server = None
    thread = None
    calls: list[int] = []
    judge: Any = JudgeDouble()
    if candidate == 5:

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                calls.append(1)
                self.rfile.read(int(self.headers["Content-Length"]))
                body = json.dumps(
                    {"choices": [{"message": {"content": '{"Composition":{"score":2}}'}}]}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: Any) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        settings = json.loads(Path(__file__).with_name("profile.example.json").read_text(encoding="utf-8"))[
            "qjudger"
        ]
        settings.update(
            endpoint=f"http://127.0.0.1:{server.server_port}/v1",
            model="double",
            call_budget=2,
            prompt_data=Path(__file__).with_name("qjudger_prompts.json"),
            ledger=state / "calls.json",
        )
        judge = QJudgerClient(settings, tmp_path, secret=Secret("owned-test-key"))
    try:
        result = score_profile(
            profile,
            profile_path,
            tmp_path,
            vlm=PipelineVlm(VlmDouble(), "scorer", pipeline_double),
            judge_client=judge,
        )
        table = pq.read_table(result)
        assert table.num_rows == 2
        assert all(row["predicted"] is not None for row in table.to_pylist())
        assert (
            score_profile(
                profile,
                profile_path,
                tmp_path,
                vlm=PipelineVlm(VlmDouble(), "scorer", pipeline_double),
                judge_client=judge,
            )
            == result
        )
        if candidate == 5:
            assert len(calls) == 2
        else:
            first_state = state / "shards/00000000.json"
            saved = json.loads(first_state.read_text(encoding="utf-8"))
            keys = ("stage", "shard", "candidate", "profile_sha256", "artifacts", "input", "images")
            (state / "shards/00000000.pending.json").write_text(
                json.dumps({key: saved[key] for key in keys}), encoding="utf-8"
            )
            first_state.unlink()
            result.unlink()
            second_state = (state / "shards/00000001.json").read_bytes()
            assert (
                score_profile(
                    profile,
                    profile_path,
                    tmp_path,
                    vlm=PipelineVlm(VlmDouble(), "scorer", pipeline_double),
                    judge_client=judge,
                )
                == result
            )
            assert (state / "shards/00000001.json").read_bytes() == second_state
        profile_path.write_text('{"changed":true}', encoding="utf-8")
        with pytest.raises(ValueError, match="state"):
            score_profile(
                profile,
                profile_path,
                tmp_path,
                vlm=PipelineVlm(VlmDouble(), "scorer", pipeline_double),
                judge_client=judge,
            )
    finally:
        if candidate == 5:
            judge.close()
            assert server is not None and thread is not None
            stop_server(server, thread, 30)
